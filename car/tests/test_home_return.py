"""home_return 테스트. 차·카메라 없이, 가짜 위치와 가짜 마커 값으로 확인한다.

마지막 테스트는 "바퀴가 미끄러지는 가짜 차"를 0.1초씩 움직여 집까지 들어가는지 본다.
"""

import math

import pytest

from car.home_marker import MarkerSighting
from car.home_return import (
    DEFAULT_DOCK_MARKER_X_M,
    LEARN_SAMPLES,
    HomeConfig,
    HomeReturn,
    HomeState,
    HomeTracker,
    exit_motions,
    finish_message,
    wrap_angle,
)
from car.motion import MotionKind
from car.obstacle_sensor import ObstacleReading
from car.overhead_memory import Pose

DT = 0.1
NEVER = -math.inf


def clear(stamp: float, center: float | None = None) -> ObstacleReading:
    return ObstacleReading(
        stamp=stamp, left_m=None, center_m=center, right_m=None, unknown_ratio=0.0
    )


def sighting_from_pose(true_pose: Pose, marker: Pose, stamp: float) -> MarkerSighting:
    """집 기준 차 위치(true_pose)에서 보이는 마커 값 (카메라가 완벽하다고 칠 때)."""
    x, y = true_pose.to_car(marker.x, marker.y)
    return MarkerSighting(x, y, wrap_angle(marker.theta - true_pose.theta), stamp)


def docked_tracker() -> HomeTracker:
    """집 안에서 켜져 마커를 배운 상태."""
    tracker = HomeTracker()
    for i in range(LEARN_SAMPLES):
        tracker.observe(MarkerSighting(0.30, 0.0, 0.0, stamp=i * DT))
    return tracker


# ---------- HomeTracker ----------


@pytest.mark.parametrize(
    "pose",
    [Pose(-0.7, 0.0, 0.0), Pose(-1.2, 0.4, 0.3), Pose(-0.5, -0.3, -0.6), Pose(0.2, 1.0, -2.5)],
)
def test_pose_from_marker_inverts_sighting(pose):
    tracker = HomeTracker()
    got = tracker.pose_from_marker(sighting_from_pose(pose, tracker.dock_marker, 0.0))
    assert got.x == pytest.approx(pose.x)
    assert got.y == pytest.approx(pose.y)
    assert got.theta == pytest.approx(pose.theta)


def test_learns_home_when_started_inside_house():
    tracker = HomeTracker()
    assert tracker.learning and not tracker.docked
    for i in range(LEARN_SAMPLES):
        tracker.observe(MarkerSighting(0.26 + (i % 2) * 0.02, 0.01, 0.0, stamp=i))
    assert tracker.learned and tracker.docked and tracker.pose_known
    assert tracker.dock_marker.x == pytest.approx(0.27)
    assert tracker.dock_marker.y == pytest.approx(0.01)
    assert not tracker.learning


def test_far_marker_at_start_is_not_learned():
    tracker = HomeTracker()
    for i in range(LEARN_SAMPLES * 2):
        tracker.observe(MarkerSighting(1.5, 0.0, 0.0, stamp=i))
    assert not tracker.learned and not tracker.docked
    assert tracker.ever_seen
    assert tracker.dock_marker.x == DEFAULT_DOCK_MARKER_X_M  # 기본값 그대로


def test_advance_moves_and_leaves_dock():
    tracker = docked_tracker()
    tracker.advance(0.2, 0.0, 0.0, 1.0)
    assert tracker.pose.x == pytest.approx(0.2)
    assert not tracker.docked
    tracker.advance(0.0, 0.0, math.pi / 2, 1.0)
    tracker.advance(0.1, 0.0, 0.0, 1.0)
    assert tracker.pose.y == pytest.approx(0.1)


def test_first_fix_is_trusted_then_blended():
    tracker = HomeTracker(fix_gain=0.5)
    tracker.advance(0.1, 0.0, 0.0, 0.1)  # 집 밖에서 켜졌다 (배우기 끝)
    true = Pose(-1.0, 0.2, 0.1)
    tracker.observe(sighting_from_pose(true, tracker.dock_marker, 5.0))
    assert tracker.pose_known and tracker.last_fix_at == 5.0
    assert tracker.pose.x == pytest.approx(-1.0)
    moved = Pose(-0.8, 0.2, 0.1)
    tracker.observe(sighting_from_pose(moved, tracker.dock_marker, 5.1))
    assert tracker.pose.x == pytest.approx(-0.9)  # 반만 믿는다


def test_set_docked_clears_error():
    tracker = docked_tracker()
    tracker.advance(0.2, 0.05, 0.3, 2.0)
    tracker.set_docked()
    assert tracker.pose == Pose() and tracker.docked


@pytest.mark.parametrize(
    "kw", [{"exit_m": 0.31}, {"entry_m": 0}, {"aligned_rad": 1.0}, {"max_align_rounds": 0}]
)
def test_bad_config_rejected(kw):
    with pytest.raises(ValueError):
        HomeConfig(**kw)


# ---------- HomeReturn: 단계별 ----------


def test_unknown_pose_starts_by_searching():
    home = HomeReturn()
    home.start(0.0, pose_known=False)
    assert home.state is HomeState.SEARCH
    cmd = home.update(Pose(), NEVER, clear(0.0), 0.1)
    assert cmd.angular_radps > 0 and cmd.linear_mps == 0


def test_search_gives_up_after_full_turn():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    now = 0.0
    while home.active and now < 60:
        now += DT
        home.update(Pose(), NEVER, clear(now), now)
    assert home.state is HomeState.LOST and home.finish_reason == "not_found"
    assert now == pytest.approx(2 * math.pi / cfg.search_radps, abs=0.2)


def test_search_finds_marker_then_settles():
    home = HomeReturn()
    home.start(0.0, pose_known=False)
    home.update(Pose(), NEVER, clear(0.1), 0.1)
    cmd = home.update(Pose(), 0.2, clear(0.3), 0.3)
    assert cmd.is_stop and home.state is HomeState.SETTLE


def test_turns_toward_entry_first():
    home = HomeReturn()
    home.start(0.0, pose_known=True)
    # 차는 집 앞 1.5m, 집 반대쪽을 보고 있다 → 먼저 제자리에서 돈다
    cmd = home.update(Pose(-1.5, 0.0, math.pi), NEVER, clear(0.0), 0.0)
    assert cmd.linear_mps == 0 and cmd.angular_radps != 0
    assert home.state is HomeState.TO_ENTRY


def test_drives_to_entry_when_facing_it():
    home = HomeReturn()
    home.start(0.0, pose_known=True)
    cmd = home.update(Pose(-1.5, 0.0, 0.0), NEVER, clear(0.0), 0.0)
    assert cmd.linear_mps > 0 and cmd.reason == "to_entry"


def test_close_obstacle_on_the_way_blocks():
    home = HomeReturn()
    home.start(0.0, pose_known=True)
    home.update(Pose(-1.5, 0.0, 0.0), NEVER, clear(0.0, center=0.30), 0.0)
    assert home.state is HomeState.BLOCKED and home.finish_reason == "obstacle"


def test_obstacle_beyond_entry_point_is_ignored():
    # 입구 지점까지 10cm 남았고, 35cm 앞의 것은 집 앞면이다 → 도착해도 25cm 남는다
    home = HomeReturn()
    home.start(0.0, pose_known=True)
    cmd = home.update(Pose(-0.8, 0.0, 0.0), NEVER, clear(0.0, center=0.35), 0.0)
    assert cmd.linear_mps > 0


def test_waits_without_obstacle_data():
    home = HomeReturn()
    home.start(0.0, pose_known=True)
    cmd = home.update(Pose(-1.5, 0.0, 0.0), NEVER, None, 0.0)
    assert cmd.is_stop and cmd.reason == "no_data" and home.active


def test_no_marker_at_entry_starts_search_toward_house():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True)
    at_entry = Pose(-cfg.entry_m, 0.0, 0.0)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    assert home.state is HomeState.SETTLE
    t = cfg.settle_s + cfg.fix_wait_s + 0.01
    home.update(at_entry, NEVER, clear(t), t)
    assert home.state is HomeState.SEARCH


def test_lined_up_after_settle_goes_dock():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True)
    at_entry = Pose(-cfg.entry_m, 0.01, 0.0)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    fix = cfg.settle_s + 0.05
    home.update(at_entry, fix, clear(fix), fix)
    assert home.state is HomeState.DOCK


def test_dock_moves_slowly_and_corrects_side():
    cfg = HomeConfig()
    home = _home_in_dock(cfg)
    cmd = home.update(Pose(-0.5, 0.02, 0.0), 10.0, None, 10.0)  # 장애물 값이 없어도 간다
    assert 0 < cmd.linear_mps <= cfg.dock_mps
    assert cmd.side_mps < 0  # 왼쪽으로 2cm 벗어남 → 오른쪽 옆걸음
    assert abs(cmd.side_mps) <= cfg.dock_side_mps


def test_dock_loses_marker_far_from_home():
    cfg = HomeConfig()
    home = _home_in_dock(cfg)
    home.update(Pose(-0.5, 0.0, 0.0), 10.0 - cfg.fix_max_age_s - 0.1, None, 10.0)
    assert home.active  # 잠깐은 서서 기다린다
    home.update(Pose(-0.5, 0.0, 0.0), 10.0 - cfg.lost_timeout_s - 0.1, None, 10.0)
    assert home.state is HomeState.LOST and home.finish_reason == "marker_lost"


def test_dock_finishes_blind_when_very_close():
    cfg = HomeConfig()
    home = _home_in_dock(cfg)
    cmd = home.update(Pose(-0.05, 0.0, 0.0), NEVER, None, 10.0)
    assert cmd.linear_mps > 0
    home.update(Pose(-0.005, 0.0, 0.0), NEVER, None, 10.1)
    assert home.state is HomeState.DOCKED and home.finish_reason == "docked"


def test_stop_and_time_limit():
    home = HomeReturn(HomeConfig(max_run_s=5))
    home.start(0.0, pose_known=True)
    home.stop()
    assert home.update(Pose(-1, 0, 0), NEVER, clear(0), 0.1).is_stop
    assert home.finish_reason == "stopped" and not home.active
    home.start(0.0, pose_known=True)
    home.update(Pose(-1, 0, 0), NEVER, clear(5), 5.0)
    assert home.state is HomeState.TIME_LIMIT


def _home_in_dock(cfg: HomeConfig) -> HomeReturn:
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True)
    at_entry = Pose(-cfg.entry_m, 0.0, 0.0)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    fix = cfg.settle_s + 0.05
    home.update(at_entry, fix, clear(fix), fix)
    assert home.state is HomeState.DOCK
    return home


# ---------- 나가기·문구 ----------


def test_exit_motions_back_then_half_turn():
    back, turn = exit_motions(HomeConfig(exit_m=0.30), turn_speed_rad_s=1.0)
    assert back.kind is MotionKind.BACKWARD
    assert -back.linear_x * back.duration_s == pytest.approx(0.30)
    assert turn.kind is MotionKind.TURN
    assert turn.angular_z * turn.duration_s == pytest.approx(math.pi)


def test_finish_messages():
    assert finish_message("docked") == "집에 도착했어요"
    assert "못 찾" in finish_message("not_found")
    assert "weird" in finish_message("weird")


# ---------- 가짜 차로 끝까지 ----------


def _simulate(start: Pose, *, slip: float, turn_slip: float, steps: int = 1500):
    """바퀴가 미끄러지는 가짜 차. 기억(tracker)은 보낸 속도로, 실제 위치는 미끄러진 만큼 덜 간다.

    카메라는 마커가 정면 ±35°, 0.15~2.5m 안에 있을 때만 본다.
    """
    tracker = docked_tracker()
    marker = tracker.dock_marker
    # 집에서 나와 start까지 가는 동안 생긴 오차를 흉내: 기억은 start보다 15cm·10° 틀려 있다
    tracker.advance(0.0, 0.0, 0.0, DT)
    tracker._pose = Pose(start.x + 0.15, start.y - 0.10, start.theta + math.radians(10))
    true = start
    home = HomeReturn()
    now = 100.0
    home.start(now, tracker.pose_known)
    for _ in range(steps):
        x, y = true.to_car(marker.x, marker.y)
        if 0.15 <= x <= 2.5 and abs(math.atan2(y, x)) <= math.radians(35):
            tracker.observe(sighting_from_pose(true, marker, now))
        cmd = home.update(tracker.pose, tracker.last_fix_at, clear(now), now)
        if not home.active:
            break
        tracker.advance(cmd.linear_mps, cmd.side_mps, cmd.angular_radps, DT)
        mid = true.theta + cmd.angular_radps * turn_slip * DT / 2
        c, s = math.cos(mid), math.sin(mid)
        vx, vy = cmd.linear_mps * slip, cmd.side_mps * slip
        true = Pose(
            true.x + (vx * c - vy * s) * DT,
            true.y + (vx * s + vy * c) * DT,
            true.theta + cmd.angular_radps * turn_slip * DT,
        )
        now += DT
    return home, true


@pytest.mark.parametrize(
    "start",
    [Pose(-2.0, 0.8, 2.5), Pose(-1.2, -0.9, -1.0), Pose(-0.9, 0.3, 0.0)],
    ids=["far-left-facing-away", "right-side", "near-entry"],
)
def test_returns_home_despite_wheel_slip(start):
    home, true = _simulate(start, slip=0.9, turn_slip=1.1)
    assert home.state is HomeState.DOCKED, home.finish_reason
    assert abs(true.x) <= 0.03
    assert abs(true.y) <= 0.03
    assert abs(math.degrees(wrap_angle(true.theta))) <= 5
