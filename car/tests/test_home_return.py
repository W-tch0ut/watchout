"""home_return 테스트 (후면주차). 차·카메라 없이, 가짜 위치와 가짜 마커 값으로 확인한다.

집 기준 좌표: 주차한 차 중심이 원점, +x는 주차했을 때 차 앞(방 쪽). 마커는 차 뒤 벽 (-0.20, 0).
마지막 테스트는 "바퀴가 미끄러지는 가짜 차"를 0.1초씩 움직여 후면주차까지 하는지 본다.
"""

import math
import random

import pytest

from car.gyro_yaw import GyroYaw
from car.home_marker import MarkerSighting
from car.home_return import (
    DEFAULT_DOCK_GAP_M,
    DOCKED_HEADING_TOLERANCE_RAD,
    DOCKED_POSITION_TOLERANCE_M,
    HEADING_ANCHOR_FIXES,
    HomeConfig,
    HomeReturn,
    HomeState,
    HomeTracker,
    align_detail,
    finish_message,
    finish_state,
    stage_message,
    wrap_angle,
)
from car.obstacle_sensor import ObstacleReading
from car.overhead_memory import Pose

DT = 0.1
NEVER = -math.inf
FACING_WALL = math.pi


def clear(
    stamp: float,
    center: float | None = None,
    left: float | None = None,
    right: float | None = None,
) -> ObstacleReading:
    return ObstacleReading(
        stamp=stamp, left_m=left, center_m=center, right_m=right, unknown_ratio=0.0
    )


# 4m × 4m 방: 마커 벽 x = -0.20 (주차 자리 뒤), 방은 x -0.20 ~ 3.80, y -2 ~ 2
ROOM = (-DEFAULT_DOCK_GAP_M, 4.0 - DEFAULT_DOCK_GAP_M, -2.0, 2.0)
LENS_X = 0.09
DEPTH_RANGE_M = 2.0


def room_reading(true: Pose, now: float) -> ObstacleReading:
    """차 앞 방향으로 벽까지 거리 (렌즈 기준). 깊이 카메라 범위 밖이면 None(비었음)."""
    x0, x1, y0, y1 = ROOM
    c, s = math.cos(true.theta), math.sin(true.theta)
    hits = []
    if c > 1e-9:
        hits.append((x1 - true.x) / c)
    if c < -1e-9:
        hits.append((x0 - true.x) / c)
    if s > 1e-9:
        hits.append((y1 - true.y) / s)
    if s < -1e-9:
        hits.append((y0 - true.y) / s)
    ahead = min(hits) - LENS_X
    center = ahead if ahead <= DEPTH_RANGE_M else None
    return ObstacleReading(stamp=now, left_m=None, center_m=center, right_m=None, unknown_ratio=0.0)


def sighting_from_pose(true_pose: Pose, marker: Pose, stamp: float) -> MarkerSighting:
    """집 기준 차 위치(true_pose)에서 보이는 마커 값 (카메라가 완벽하다고 칠 때)."""
    x, y = true_pose.to_car(marker.x, marker.y)
    return MarkerSighting(x, y, wrap_angle(marker.theta - true_pose.theta), stamp)


# ---------- HomeTracker ----------


def test_dock_marker_is_behind_parked_car():
    tracker = HomeTracker()
    assert tracker.dock_marker == Pose(-DEFAULT_DOCK_GAP_M, 0.0, math.pi)
    # 주차 자리에서 켜면 위치를 안다
    assert tracker.docked and tracker.pose_known and tracker.home_known


def test_unknown_start_does_not_know_pose():
    tracker = HomeTracker(start_docked=False)
    assert not tracker.docked and not tracker.pose_known and not tracker.home_known


@pytest.mark.parametrize(
    "pose",
    [Pose(0.5, 0.0, math.pi), Pose(1.2, 0.4, 2.8), Pose(0.8, -0.3, -2.6), Pose(2.0, 1.0, 0.3)],
)
def test_pose_from_marker_inverts_sighting(pose):
    tracker = HomeTracker()
    got = tracker.pose_from_marker(sighting_from_pose(pose, tracker.dock_marker, 0.0))
    assert got.x == pytest.approx(pose.x)
    assert got.y == pytest.approx(pose.y)
    assert wrap_angle(got.theta - pose.theta) == pytest.approx(0.0, abs=1e-9)


def test_marker_straight_ahead_means_car_faces_wall():
    # 벽 앞 0.7m에서 마커를 정면으로 본다 → 주차 자리에서 0.5m 앞, 벽을 보고 있다
    tracker = HomeTracker()
    got = tracker.pose_from_marker(MarkerSighting(0.70, 0.0, 0.0, 0.0))
    assert got.x == pytest.approx(0.50)
    assert got.y == pytest.approx(0.0)
    assert abs(wrap_angle(got.theta - FACING_WALL)) < 1e-9


def test_advance_moves_and_leaves_dock():
    tracker = HomeTracker()
    tracker.advance(0.2, 0.0, 0.0, 1.0)
    assert tracker.pose.x == pytest.approx(0.2)
    assert not tracker.docked
    tracker.advance(0.0, 0.0, math.pi / 2, 1.0)
    tracker.advance(0.1, 0.0, 0.0, 1.0)
    assert tracker.pose.y == pytest.approx(0.1)


def test_small_wiggle_stays_docked():
    # 2026-12-09 실물: 바퀴 확인이 왼쪽 10° → 오른쪽 7°만 돌아 3° 틀어진 채 남았는데
    # 집이 아니라고 봐서 이리 와가 앞만 보지 않고 세 방향을 다 둘러봤다
    tracker = HomeTracker()
    tracker.advance(0.0, 0.0, 1.0, math.radians(10.3), yaw_rate=1.0)
    tracker.advance(0.0, 0.0, -1.0, math.radians(6.9), yaw_rate=-1.0)
    assert tracker.docked


def test_turning_past_tolerance_leaves_dock():
    tracker = HomeTracker()
    tracker.advance(0.0, 0.0, 1.0, DOCKED_HEADING_TOLERANCE_RAD + 0.01, yaw_rate=1.0)
    assert not tracker.docked


def test_moving_past_tolerance_leaves_dock_even_after_coming_back():
    # 한 번 벗어나면 돌아와도 집으로 보지 않는다 (쌓인 오차를 모름, 집 가기·마커로만 다시 집)
    tracker = HomeTracker()
    tracker.advance(0.1, 0.0, 0.0, DOCKED_POSITION_TOLERANCE_M / 0.1 + 0.1)
    tracker.advance(-0.1, 0.0, 0.0, DOCKED_POSITION_TOLERANCE_M / 0.1 + 0.1)
    assert not tracker.docked


def test_advance_uses_gyro_for_turning():
    tracker = HomeTracker()
    # 1rad/s로 돌라고 보냈지만 바퀴가 미끄러져 자이로로는 0.9rad/s
    tracker.advance(0.0, 0.0, 1.0, 1.0, yaw_rate=0.9)
    assert tracker.pose.theta == pytest.approx(0.9)


def test_gyro_alone_does_not_leave_dock():
    # 보낸 속도가 0이면 자이로가 조금 흔들려도 주차 상태는 그대로
    tracker = HomeTracker()
    tracker.advance(0.0, 0.0, 0.0, DT, yaw_rate=0.0)
    assert tracker.docked


def test_first_fix_is_trusted_then_blended():
    tracker = HomeTracker(fix_gain=0.5, start_docked=False)
    true = Pose(1.0, 0.2, 3.0)
    tracker.observe(sighting_from_pose(true, tracker.dock_marker, 5.0))
    assert tracker.pose_known and tracker.home_known and tracker.last_fix_at == 5.0
    assert tracker.pose.x == pytest.approx(1.0)
    moved = Pose(0.8, 0.2, 3.0)
    tracker.observe(sighting_from_pose(moved, tracker.dock_marker, 5.1))
    assert tracker.pose.x == pytest.approx(0.9)  # 반만 믿는다


def test_set_docked_clears_error():
    tracker = HomeTracker()
    tracker.advance(0.2, 0.05, 0.3, 2.0)
    tracker.set_docked()
    assert tracker.pose == Pose() and tracker.docked


@pytest.mark.parametrize("kw", [{"dock_gap_m": 0}, {"fix_gain": 0}, {"fix_gain": 1.5}])
def test_bad_tracker_rejected(kw):
    with pytest.raises(ValueError):
        HomeTracker(**kw)


@pytest.mark.parametrize(
    "kw",
    [
        {"back_m": 0.31},  # 뒤 카메라가 없어 30cm까지만
        {"back_m": 0.5, "entry_m": 0.5},
        {"entry_m": 0},
        {"aligned_rad": 1.0},
        {"max_align_rounds": 0},
    ],
)
def test_bad_config_rejected(kw):
    with pytest.raises(ValueError):
        HomeConfig(**kw)


# ---------- HomeReturn: 단계별 ----------


def test_unknown_pose_starts_by_searching():
    home = HomeReturn()
    home.start(0.0, pose_known=False)
    assert home.state is HomeState.SEARCH and home.needs_marker
    cmd = home.update(Pose(), NEVER, clear(0.0), 0.1)
    assert cmd.angular_radps > 0 and cmd.linear_mps == 0


def test_search_gives_up_after_full_turn():
    cfg = HomeConfig(max_explores=0)  # 넓은 쪽으로 가 보기 없이
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    now = 0.0
    while home.active and now < 60:
        now += DT
        home.update(Pose(), NEVER, clear(now), now)
    assert home.state is HomeState.LOST and home.finish_reason == "not_found"
    # 30°씩 돌고 서서 보기를 한 바퀴 + 한 칸
    cycle = cfg.search_step_rad / cfg.search_radps + cfg.search_look_s
    steps = math.ceil(2 * math.pi / cfg.search_step_rad) + 1
    assert now == pytest.approx(steps * cycle, abs=0.2)


def test_search_finds_marker_then_settles():
    home = HomeReturn()
    home.start(0.0, pose_known=False)
    home.update(Pose(), NEVER, clear(0.1), 0.1)
    cmd = home.update(Pose(), 0.2, clear(0.3), 0.3)
    assert cmd.is_stop and home.state is HomeState.SETTLE


def test_turns_toward_entry_first():
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    # 방 안 1.5m, 벽 반대쪽(방 쪽)을 보고 있다 → 먼저 제자리에서 돈다
    cmd = home.update(Pose(1.5, 0.0, 0.0), NEVER, clear(0.0), 0.0)
    assert cmd.linear_mps == 0 and cmd.angular_radps != 0
    assert home.state is HomeState.TO_ENTRY


def test_drives_to_entry_when_facing_it():
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, clear(0.0), 0.0)
    assert cmd.linear_mps > 0 and cmd.reason == "to_entry"


def test_close_obstacle_on_the_way_sidesteps():
    """2026-12-16 사용자 결정: 입구로 가는 길이 막히면 멈추지 않고 옆걸음으로 비켜 간다."""
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, clear(0.0, center=0.30), 0.0)
    assert home.state is HomeState.SIDESTEP and home.active
    assert cmd.linear_mps == 0 and cmd.side_mps != 0 and cmd.reason == "sidestep"
    assert home.blocked_at_m == pytest.approx(0.30)


def test_wall_beyond_entry_point_is_ignored():
    # 입구 지점까지 20cm 남았고 38cm 앞은 벽이다 → 도착해도 18cm 남으니 계속 간다
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(0.7, 0.0, FACING_WALL), NEVER, clear(0.0, center=0.38), 0.0)
    assert cmd.linear_mps > 0


def test_waits_without_obstacle_data():
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, None, 0.0)
    assert cmd.is_stop and cmd.reason == "no_data" and home.active


def test_at_entry_faces_wall_then_settles():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(cfg.entry_m, 0.0, 0.0), NEVER, clear(0.0), 0.0)
    assert home.state is HomeState.FACE_WALL and cmd.angular_radps != 0
    home.update(Pose(cfg.entry_m, 0.0, FACING_WALL), NEVER, clear(0.1), 0.1)
    assert home.state is HomeState.SETTLE


def test_no_marker_at_entry_starts_search():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    at_entry = Pose(cfg.entry_m, 0.0, FACING_WALL)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    assert home.state is HomeState.SETTLE
    t = cfg.settle_s + cfg.fix_wait_s + 0.01
    home.update(at_entry, NEVER, clear(t), t)
    assert home.state is HomeState.SEARCH


def _settled(home: HomeReturn, cfg: HomeConfig, pose: Pose) -> float:
    """입구에서 벽을 보고 선 뒤 pose로 다시 잰다. 잰 시각을 돌려준다."""
    home.update(Pose(cfg.entry_m, 0.0, FACING_WALL), NEVER, clear(0.0), 0.0)
    assert home.state is HomeState.SETTLE
    fix = cfg.settle_s + cfg.measure_s + 0.05
    home.update(pose, fix, clear(fix), fix)
    return fix


def test_misaligned_near_entry_sidesteps_instead_of_turning():
    """2026-12-09 실물: 입구에서 몇 cm 벗어나면 "돌기 → 가기 → 벽 보기"를 3번 하며
    좌우로 돌기만 했다. 이제 입구 근처면 벽을 본 채 옆걸음으로 맞춘다."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    fix = _settled(home, cfg, Pose(cfg.entry_m, 0.08, FACING_WALL))
    assert home.state is HomeState.APPROACH
    cmd = home.update(Pose(cfg.entry_m, 0.08, FACING_WALL), fix, None, fix + 0.1)
    # 좌우가 맞기 전에는 앞으로 가지 않고, 돌지 않고 옆걸음만
    assert cmd.linear_mps == pytest.approx(0) and cmd.reason == "align"
    assert cmd.side_mps > 0 and abs(cmd.angular_radps) < cfg.min_turn_radps
    # 맞으면 앞으로
    cmd = home.update(Pose(cfg.entry_m, 0.01, FACING_WALL), fix + 0.2, None, fix + 0.2)
    assert cmd.linear_mps > 0 and cmd.reason == "approach"


def test_small_side_error_still_moves_the_wheels():
    """옆걸음이 너무 느리면 바퀴가 안 돈다 → 남은 좌우가 있으면 min_side_mps로는 간다."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    fix = _settled(home, cfg, Pose(cfg.entry_m, 0.05, FACING_WALL))
    cmd = home.update(Pose(cfg.entry_m, 0.025, FACING_WALL), fix, None, fix + 0.1)
    assert abs(cmd.side_mps) == pytest.approx(cfg.min_side_mps)


def test_far_from_entry_goes_back_then_never_gives_up():
    cfg = HomeConfig(max_align_rounds=2)
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    off = Pose(cfg.entry_m + 0.3, 0.2, FACING_WALL)
    _settled(home, cfg, off)
    assert home.state is HomeState.TO_ENTRY  # 입구에서 많이 벗어났다 → 다시 간다
    # 다시 서서 재도 또 벗어나 있다 → 그래도 멈추지 않고 맞추며 다가간다
    _settled(home, cfg, off)
    assert home.state is HomeState.APPROACH and home.active


def test_align_error_kept_for_phone():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    _settled(home, cfg, Pose(cfg.entry_m, 0.12, FACING_WALL - 0.05))
    lateral, heading = home.align_error
    assert lateral == pytest.approx(0.12) and heading == pytest.approx(0.05)
    assert align_detail(home.align_error) == "마커 앞에서 오른쪽으로 12cm 벗어남, 각도 3°"


def test_side_offset_moves_the_parking_line():
    """늘 한쪽으로 치우쳐 서면 side_offset_m만큼 옮겨 맞춘다."""
    cfg = HomeConfig(side_offset_m=0.05)
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    fix = _settled(home, cfg, Pose(cfg.entry_m, 0.05, FACING_WALL))
    cmd = home.update(Pose(cfg.entry_m, 0.05, FACING_WALL), fix, None, fix + 0.1)
    assert cmd.reason == "approach" and cmd.side_mps == pytest.approx(0)  # 5cm 옆이 이제 가운데


def test_face_wall_turns_fast_enough_and_stops_when_passing():
    """제자리 회전은 바퀴가 도는 속도(min_turn_radps) 이상. 지나치면 되돌아 돌지 않는다."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    cmd = home.update(Pose(cfg.entry_m, 0.0, FACING_WALL - math.radians(6)), NEVER, clear(0), 0)
    assert home.state is HomeState.FACE_WALL
    assert cmd.angular_radps == pytest.approx(cfg.min_turn_radps)
    # 반대쪽으로 5° 지나쳤다 (4° 밖) → 그 자리에서 멈춘다
    home.update(Pose(cfg.entry_m, 0.0, FACING_WALL + math.radians(5)), NEVER, clear(0.1), 0.1)
    assert home.state is HomeState.SETTLE


def test_reanchor_heading_once_when_facing_wall_at_entry():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.update(Pose(cfg.entry_m, 0.0, FACING_WALL), NEVER, clear(0.0), 0.0)
    assert home.state is HomeState.SETTLE
    assert home.take_reanchor() is True
    assert home.take_reanchor() is False
    assert HomeReturn(HomeConfig(reanchor_at_entry=False)).take_reanchor() is False


def test_tracker_reanchor_fixes_a_bent_heading():
    """방향이 6° 틀린 채 입구에 섰다 → 마커로는 7cm 옆이라고 본다. 방향을 다시 잡으면 가운데."""
    tracker = HomeTracker(start_docked=True)
    marker = tracker.dock_marker
    true = Pose(0.5, 0.0, FACING_WALL)
    tracker._pose = Pose(0.5, 0.0, FACING_WALL + math.radians(6))
    for i in range(10):
        tracker.observe(sighting_from_pose(true, marker, float(i) / 10))
    assert abs(tracker.pose.y) > 0.05  # 틀린 방향으로 계산한 좌우
    tracker.reanchor_heading()
    for i in range(12):
        tracker.observe(sighting_from_pose(true, marker, 2 + float(i) / 10))
    assert abs(tracker.pose.y) < 0.01
    assert abs(wrap_angle(tracker.pose.theta - FACING_WALL)) < math.radians(0.5)
    assert tracker.heading_anchored


def _home_in(state: HomeState, cfg: HomeConfig) -> HomeReturn:
    """입구에서 마커로 맞춘 뒤 APPROACH까지 간 상태 (state가 TURN이면 거기까지)."""
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    at_entry = Pose(cfg.entry_m, 0.01, FACING_WALL)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    fix = cfg.settle_s + cfg.measure_s + 0.05
    home.update(at_entry, fix, clear(fix), fix)
    assert home.state is HomeState.APPROACH
    if state is HomeState.TURN:
        home.update(Pose(cfg.back_m, 0.0, FACING_WALL), 10.0, None, 10.0)
        assert home.state is HomeState.TURN
    return home


def test_approach_moves_slowly_toward_wall_and_corrects_side():
    cfg = HomeConfig()
    home = _home_in(HomeState.APPROACH, cfg)
    cmd = home.update(Pose(0.45, 0.02, FACING_WALL), 10.0, None, 10.0)  # 장애물 값 없어도 간다
    assert 0 < cmd.linear_mps <= cfg.approach_mps  # 벽 쪽(차 앞)으로
    # 집 기준 왼쪽(+y)으로 2cm 벗어남. 벽을 보고 있어 차 기준으로는 오른쪽이다 → 왼쪽(+) 옆걸음
    assert cmd.side_mps > 0
    assert abs(cmd.side_mps) <= cfg.side_mps
    assert home.needs_marker


def test_approach_loses_marker():
    cfg = HomeConfig()
    home = _home_in(HomeState.APPROACH, cfg)
    pose = Pose(0.45, 0.0, FACING_WALL)
    home.update(pose, 10.0 - cfg.fix_max_age_s - 0.1, None, 10.0)
    assert home.active  # 잠깐은 서서 기다린다
    home.update(pose, 10.0 - cfg.lost_timeout_s - 0.1, None, 10.0)
    assert home.state is HomeState.LOST and home.finish_reason == "marker_lost"


def test_turns_around_at_turn_point_without_marker():
    cfg = HomeConfig()
    home = _home_in(HomeState.TURN, cfg)
    assert not home.needs_marker  # 도는 동안 마커는 안 찾는다
    cmd = home.update(Pose(cfg.back_m, 0.0, FACING_WALL), NEVER, None, 10.1)
    assert cmd.linear_mps == 0 and cmd.angular_radps != 0 and cmd.reason == "turn_around"
    # 방 쪽을 보면 뒤로 간다
    cmd = home.update(Pose(cfg.back_m, 0.0, 0.01), NEVER, None, 10.2)
    assert home.state is HomeState.BACK
    assert cmd.linear_mps < 0 and abs(cmd.linear_mps) <= cfg.back_mps


def test_back_finishes_docked():
    cfg = HomeConfig()
    home = _home_in(HomeState.TURN, cfg)
    home.update(Pose(cfg.back_m, 0.0, 0.0), NEVER, None, 10.1)
    assert home.state is HomeState.BACK
    cmd = home.update(Pose(0.10, 0.02, 0.0), NEVER, None, 10.2)
    assert cmd.linear_mps < 0
    assert cmd.side_mps < 0  # 왼쪽으로 2cm → 오른쪽 옆걸음 (방 쪽을 보고 있어 집 기준과 같다)
    home.update(Pose(0.005, 0.0, 0.0), NEVER, None, 10.3)
    assert home.state is HomeState.DOCKED and home.finish_reason == "docked"


def test_stop_and_time_limit():
    home = HomeReturn(HomeConfig(max_run_s=5))
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.stop()
    assert home.update(Pose(1, 0, 0), NEVER, clear(0), 0.1).is_stop
    assert home.finish_reason == "stopped" and not home.active
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.update(Pose(1, 0, 0), NEVER, clear(5), 5.0)
    assert home.state is HomeState.TIME_LIMIT


def test_finish_messages():
    assert finish_message("docked") == "집에 도착했어요"
    assert "못 찾" in finish_message("not_found")
    assert "똑바로" in finish_message("cannot_align")
    assert "weird" in finish_message("weird")


# ---------- 가짜 차로 끝까지 ----------


def _simulate(
    start: Pose,
    *,
    slip: float,
    turn_slip: float,
    docked: bool,
    steps: int = 2000,
    rng: random.Random | None = None,
    believed: Pose | None = None,
    view_m: float = 2.5,
    room: bool = False,
):
    """바퀴가 미끄러지는 가짜 차.

    - 앞뒤·옆은 보낸 속도의 slip배만 실제로 간다 (기억은 보낸 속도로 더하니 틀린다).
    - 회전은 turn_slip배만 실제로 돈다. 자이로는 실제 회전을 재므로 기억도 그 값을 쓴다.
    - 카메라는 마커가 정면 ±35°, 0.15~2.5m 안에 있을 때만 본다.
    - rng가 있으면 마커 각도가 실제 차처럼 ±8° 두 답 중 하나로 튀고, 위치는 1cm 안으로 흔들린다.
    - believed: 기억 속 위치 (손으로 옮겨서 실제와 다름). view_m: 마커가 보이는 거리.
    - room: 4m × 4m 방(마커 벽 가운데)의 벽까지 앞 거리를 장애물 값으로 준다. 아니면 늘 비었음.
    """
    tracker = HomeTracker(start_docked=docked)
    marker = tracker.dock_marker
    if docked:
        # 집에서 나와 start까지 오며 생긴 오차: 위치 15cm, 방향은 자이로라 2°
        tracker.advance(0.1, 0.0, 0.0, DT)
        tracker._pose = believed or Pose(
            start.x + 0.15, start.y - 0.10, start.theta + math.radians(2)
        )
    true = start
    home = HomeReturn()
    now = 100.0
    home.start(now, tracker.pose_known, tracker.last_fix_at, tracker.pose)
    if home.relocalize:
        tracker.relocalize()
    for _ in range(steps):
        x, y = true.to_car(marker.x, marker.y)
        if home.needs_marker and 0.15 <= x <= view_m and abs(math.atan2(y, x)) <= math.radians(35):
            s = sighting_from_pose(true, marker, now)
            if rng is not None:
                s = MarkerSighting(
                    s.x_m + rng.uniform(-0.01, 0.01),
                    s.y_m + rng.uniform(-0.01, 0.01),
                    s.heading_rad + math.radians(rng.choice((-8.0, 8.0))),
                    now,
                )
            tracker.observe(s)
        reading = room_reading(true, now) if room else clear(now)
        cmd = home.update(tracker.pose, tracker.last_fix_at, reading, now)
        if not home.active:
            break
        real_turn = cmd.angular_radps * turn_slip
        tracker.advance(cmd.linear_mps, cmd.side_mps, cmd.angular_radps, DT, yaw_rate=real_turn)
        mid = true.theta + real_turn * DT / 2
        c, s = math.cos(mid), math.sin(mid)
        vx, vy = cmd.linear_mps * slip, cmd.side_mps * slip
        true = Pose(
            true.x + (vx * c - vy * s) * DT,
            true.y + (vx * s + vy * c) * DT,
            wrap_angle(true.theta + real_turn * DT),
        )
        now += DT
    return home, true


@pytest.mark.parametrize(
    ("start", "docked"),
    [
        (Pose(2.0, 0.8, 0.5), True),
        (Pose(1.2, -0.9, -1.0), True),
        (Pose(0.9, 0.3, math.pi), True),
        (Pose(1.5, -0.4, 2.0), False),  # 어디인지 모르고 켜졌다 → 마커부터 찾는다
    ],
    ids=["far-left-facing-room", "right-side", "near-entry", "unknown-start"],
)
def test_backs_into_house_despite_wheel_slip(start, docked):
    home, true = _simulate(start, slip=0.9, turn_slip=1.1, docked=docked)
    assert home.state is HomeState.DOCKED, home.finish_reason
    # 뒤로 30cm는 기억으로만 가므로 10% 미끄러지면 3cm쯤 덜 들어간다
    assert abs(true.x) <= 0.05
    assert abs(true.y) <= 0.03
    # 자이로 덕에 180° 돌기가 정확하다: 방 쪽을 보고 선다
    assert abs(math.degrees(wrap_angle(true.theta))) <= 5


def test_every_moving_stage_has_a_phone_message():
    finished = {
        HomeState.IDLE,
        HomeState.DOCKED,
        HomeState.LOST,
        HomeState.BLOCKED,
        HomeState.TIME_LIMIT,
    }
    for state in HomeState:
        if state in finished:
            assert stage_message(state) is None  # 끝은 finish_message가 알린다
        else:
            assert stage_message(state)
    assert stage_message(HomeState.BACK) == "뒤로 주차하는 중"


# ---------- 서서 평균 내기·못 맞춘 숫자 (2026-12-04 실제 차 "집 앞에 똑바로 못 섰어요") ----------


def test_standing_still_averages_marker_noise():
    tracker = HomeTracker()
    tracker.advance(0.1, 0.0, 0.0, DT)  # 움직였다가
    tracker.advance(0.0, 0.0, 0.0, DT)  # 섰다
    true = Pose(0.5, 0.0, FACING_WALL)
    # 한 장마다 좌우가 ±6cm 흔들린다 (각도 흔들림 때문). 앞 두 장은 위치를 처음 정하는 값
    for i in range(20):
        noisy = Pose(true.x, 0.06 if i % 2 else -0.06, true.theta)
        tracker.observe(sighting_from_pose(noisy, tracker.dock_marker, i * DT))
    assert abs(tracker.pose.y) <= 0.01


def test_settle_measures_before_deciding():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    at_entry = Pose(cfg.entry_m, 0.0, FACING_WALL)
    home.update(at_entry, NEVER, clear(0.0), 0.0)
    t = cfg.settle_s + 0.1
    cmd = home.update(at_entry, t, clear(t), t)
    assert home.state is HomeState.SETTLE and cmd.reason == "measure"
    t = cfg.settle_s + cfg.measure_s + 0.05
    home.update(at_entry, t, clear(t), t)
    assert home.state is HomeState.APPROACH


def test_backs_in_with_reversed_gyro_and_noisy_marker():
    """자이로가 거꾸로 붙었고(스스로 뒤집어야 함), 마커 각도가 실제 차처럼 ±8° 두 답 중
    하나로 튄다 (2026-12-04 실측: 70cm에서 -169°·+173°). 위치는 1cm 안으로 흔들린다."""
    rng = random.Random(7)
    tracker = HomeTracker()
    gyro = GyroYaw()
    marker = tracker.dock_marker
    true = Pose(1.2, 0.3, 0.0)  # 방 쪽으로 나가 있다 (앞으로 두 번 간 뒤)
    tracker._pose = Pose(1.25, 0.25, math.radians(2))
    tracker.advance(0.1, 0.0, 0.0, DT)
    home = HomeReturn()
    now = 100.0
    home.start(now, tracker.pose_known, tracker.last_fix_at, tracker.pose)
    if home.relocalize:
        tracker.relocalize()
    for _ in range(2500):
        x, y = true.to_car(marker.x, marker.y)
        if home.needs_marker and 0.15 <= x <= 2.5 and abs(math.atan2(y, x)) <= math.radians(35):
            s = sighting_from_pose(true, marker, now)
            # 각도가 흔들리면 위치도 함께 틀린다 (마커 위치는 맞고, 마커 방향만 틀림)
            flip = math.radians(rng.choice((-8.0, 8.0)))
            tracker.observe(
                MarkerSighting(
                    s.x_m + rng.uniform(-0.01, 0.01),
                    s.y_m + rng.uniform(-0.01, 0.01),
                    s.heading_rad + flip,
                    now,
                )
            )
        cmd = home.update(tracker.pose, tracker.last_fix_at, clear(now), now)
        if not home.active:
            break
        real_turn = cmd.angular_radps * 1.1
        gyro.on_imu(-real_turn, now)  # 거꾸로 붙은 자이로
        moving = bool(cmd.linear_mps or cmd.side_mps or cmd.angular_radps)
        yaw = gyro.rate(now, moving, commanded=cmd.angular_radps)
        tracker.advance(cmd.linear_mps, cmd.side_mps, cmd.angular_radps, DT, yaw_rate=yaw)
        mid = true.theta + real_turn * DT / 2
        c, s_ = math.cos(mid), math.sin(mid)
        vx, vy = cmd.linear_mps * 0.9, cmd.side_mps * 0.9
        true = Pose(
            true.x + (vx * c - vy * s_) * DT,
            true.y + (vx * s_ + vy * c) * DT,
            wrap_angle(true.theta + real_turn * DT),
        )
        now += DT
    assert gyro.flipped
    assert home.state is HomeState.DOCKED, (home.finish_reason, home.align_error)
    assert abs(true.x) <= 0.05
    assert abs(true.y) <= 0.04
    assert abs(math.degrees(wrap_angle(true.theta))) <= 5


def test_marker_angle_ambiguity_does_not_move_position():
    """마커 각도가 ±8° 튀어도(실측), 방향을 자이로로 알고 있으면 좌우가 틀리지 않는다."""
    tracker = HomeTracker()  # 주차 자리에서 켬 → 방향을 안다
    tracker.advance(0.0, 0.0, math.pi, 1.0)  # 벽 쪽으로 돌았다 (자이로)
    true = Pose(0.5, 0.0, math.pi)
    tracker._pose = Pose(0.5, 0.0, math.pi)
    for i, flip in enumerate([8, -8, 8, 8, -8, 8]):
        s = sighting_from_pose(true, tracker.dock_marker, i * DT)
        tracker.observe(MarkerSighting(s.x_m, s.y_m, s.heading_rad + math.radians(flip), s.stamp))
    assert abs(tracker.pose.y) < 0.005
    assert tracker.pose.theta == pytest.approx(math.pi)
    # 마커 각도까지 믿으면 (예전 방식) 한 장에 좌우가 약 10cm 틀린다
    wrong = tracker.pose_from_marker(
        MarkerSighting(s.x_m, s.y_m, s.heading_rad + math.radians(8), 0.0)
    )
    assert abs(wrong.y) > 0.08


def test_without_gyro_marker_heading_is_trusted_a_little():
    tracker = HomeTracker(heading_gain=0.1)
    tracker._pose = Pose(0.5, 0.0, math.pi - 0.1)
    s = sighting_from_pose(Pose(0.5, 0.0, math.pi), tracker.dock_marker, 0.0)
    tracker.observe(s)
    assert tracker.pose.theta == pytest.approx(math.pi - 0.09)


# ---------- 어디인지 모르고 켰을 때 첫 방향 (--home-start unknown) ----------


def test_unknown_start_averages_first_heading_while_standing():
    """처음 본 한 장의 각도는 ±8° 틀릴 수 있다 → 서 있는 동안 본 각도를 평균 낸다."""
    tracker = HomeTracker(start_docked=False)
    true = Pose(0.5, 0.0, FACING_WALL)
    for i, flip in enumerate([8, -8, 8, -8, 8, -8, 8, -8, 8, -8]):
        s = sighting_from_pose(true, tracker.dock_marker, i * DT)
        tracker.observe(MarkerSighting(s.x_m, s.y_m, s.heading_rad + math.radians(flip), s.stamp))
    assert abs(math.degrees(wrap_angle(tracker.pose.theta - true.theta))) <= 1.0
    assert abs(tracker.pose.y) <= 0.01
    assert tracker.heading_anchored  # 이만큼 봤으면 그 뒤로는 자이로만 믿는다


def test_anchored_heading_is_kept_after_averaging():
    tracker = HomeTracker(start_docked=False)
    true = Pose(0.5, 0.0, FACING_WALL)
    for i in range(HEADING_ANCHOR_FIXES):
        tracker.observe(sighting_from_pose(true, tracker.dock_marker, i * DT))
    assert tracker.heading_anchored
    tracker.advance(0.05, 0.0, 0.0, DT)  # 움직였다가 다시 본 마커가 8° 틀려도
    s = sighting_from_pose(true, tracker.dock_marker, 2.0)
    tracker.observe(MarkerSighting(s.x_m, s.y_m, s.heading_rad + math.radians(8), s.stamp))
    assert tracker.pose.theta == pytest.approx(true.theta)


def test_docked_start_heading_is_anchored_from_the_beginning():
    assert HomeTracker().heading_anchored
    tracker = HomeTracker(start_docked=False)
    assert not tracker.heading_anchored
    tracker.set_docked()  # 주차를 마치면 방향도 정확히 안다
    assert tracker.heading_anchored


def test_moving_before_anchor_pulls_heading_partly():
    """움직이는 중(찾기 회전 등)에는 아직 방향을 모르니 위치처럼 fix_gain만큼 당긴다."""
    tracker = HomeTracker(start_docked=False, fix_gain=0.4)
    true = Pose(0.8, 0.0, FACING_WALL)
    tracker.observe(sighting_from_pose(true, tracker.dock_marker, 0.0))
    tracker._pose = Pose(0.8, 0.0, FACING_WALL - 0.1)
    tracker.advance(0.0, 0.0, 0.3, DT, yaw_rate=0.0)  # 도는 중 (자이로는 0이라 방향 그대로)
    tracker.observe(sighting_from_pose(true, tracker.dock_marker, 0.1))
    assert tracker.pose.theta == pytest.approx(FACING_WALL - 0.06)


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_unknown_start_parks_with_noisy_marker_angle(seed):
    """아무 데서나 켜고(--home-start unknown), 마커 각도가 ±8°씩 튀어도 집에 들어간다.
    좌우는 조금 틀려도 된다(팀: 정확한 일직선 아니어도 됨)."""
    home, true = _simulate(
        Pose(1.3, -0.4, 2.0), slip=0.9, turn_slip=1.1, docked=False, rng=random.Random(seed)
    )
    assert home.state is HomeState.DOCKED, (home.finish_reason, home.align_error)
    assert abs(true.x) <= 0.05
    assert abs(true.y) <= 0.06
    assert abs(math.degrees(wrap_angle(true.theta))) <= 6


# ---------- 출발 전에 먼저 둘러보기 (2026-12-04 실제 차: 마커 없는 쪽으로 가다 막힘) ----------


def test_known_pose_without_recent_marker_looks_around_first():
    home = HomeReturn()
    home.start(100.0, pose_known=True, last_fix_at=50.0, pose=Pose(1.0, 0.0, 0.0))
    assert home.state is HomeState.SEARCH and home.needs_marker and home.relocalize
    fresh = HomeReturn()
    fresh.start(100.0, pose_known=False)
    assert not fresh.relocalize  # 기억이 없으면 다시 잡을 것도 없다


def test_relocalize_resets_pose_and_heading_from_marker():
    tracker = HomeTracker()  # 주차 자리에서 켬 → 방향을 안다고 믿음
    tracker._pose = Pose(0.8, -0.6, 0.3)  # 그런데 손으로 옮겨 실제와 다르다
    tracker.relocalize()
    assert not tracker.pose_known and not tracker.heading_anchored
    assert tracker.pose == Pose(0.8, -0.6, 0.3)  # 못 찾으면 쓸 기억은 남긴다
    true = Pose(1.0, 0.4, 2.8)
    tracker.observe(sighting_from_pose(true, tracker.dock_marker, 1.0))
    assert tracker.pose.x == pytest.approx(true.x) and tracker.pose.y == pytest.approx(true.y)
    assert tracker.pose.theta == pytest.approx(true.theta)


def test_recent_marker_goes_straight_to_entry():
    home = HomeReturn()
    home.start(100.0, pose_known=True, last_fix_at=99.0)
    assert home.state is HomeState.TO_ENTRY


def test_looks_toward_wall_side_first():
    # 방 쪽(0)을 보고 집 오른쪽(-y)에 있으면 벽(−x)은 등 뒤 왼쪽 → 왼쪽(+)으로 돈다
    home = HomeReturn()
    home.start(0.0, pose_known=True, pose=Pose(1.0, -0.5, 0.3))
    cmd = home.update(Pose(1.0, -0.5, 0.3), NEVER, clear(0.1), 0.1)
    assert cmd.angular_radps > 0


def test_search_turns_a_step_then_stops_to_look():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    turn_s = cfg.search_step_rad / cfg.search_radps
    turning = home.update(Pose(), NEVER, clear(0.1), 0.1)
    looking = home.update(Pose(), NEVER, clear(turn_s + 0.1), turn_s + 0.1)
    t = turn_s + cfg.search_look_s + 0.1
    again = home.update(Pose(), NEVER, clear(t), t)
    assert turning.angular_radps > 0
    assert looking.is_stop and looking.reason == "look"
    assert again.angular_radps > 0 and home.state is HomeState.SEARCH


def test_not_found_but_memory_known_drives_to_entry():
    """둘러봐도 안 보이면(너무 멀다) 기억으로 입구에 간다. 기억도 없으면 not_found."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True)
    now = 0.0
    while home.state is HomeState.SEARCH and now < 60:
        now += DT
        home.update(Pose(3.0, 0.0, 0.0), NEVER, clear(now), now)
    assert home.state is HomeState.TO_ENTRY and home.active


def test_found_while_looking_does_not_use_up_align_tries():
    cfg = HomeConfig(max_align_rounds=1)
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    home.update(Pose(), NEVER, clear(0.1), 0.1)
    home.update(Pose(), 0.2, clear(0.3), 0.3)  # 찾음 → SETTLE
    far = Pose(1.5, 0.6, 2.0)  # 입구가 아닌 곳에서 잼
    t = 0.3 + cfg.settle_s + cfg.measure_s + 0.05
    home.update(far, t, clear(t), t)
    assert home.state is HomeState.TO_ENTRY  # 실패로 세지 않고 입구로 간다


def test_parks_after_being_carried_by_hand():
    """기억은 집 앞 오른쪽인데, 손으로 옮겨서 실제로는 왼쪽 멀리 있다. 둘러보고 고쳐서 들어간다."""
    home, true = _simulate(
        Pose(1.4, 0.9, -2.5),
        slip=0.9,
        turn_slip=1.1,
        docked=True,
        believed=Pose(0.8, -0.6, 0.3),
    )
    assert home.state is HomeState.DOCKED, home.finish_reason
    assert abs(true.x) <= 0.05 and abs(true.y) <= 0.03


def test_too_far_to_see_uses_memory_then_marker():
    """처음엔 너무 멀어 안 보인다(1.5m까지만 보임) → 둘러봐도 없음
    → 기억으로 다가가다 보이면 고친다."""
    home, true = _simulate(Pose(2.6, 0.5, 0.4), slip=0.9, turn_slip=1.1, docked=True, view_m=1.5)
    assert home.state is HomeState.DOCKED, home.finish_reason
    assert abs(true.x) <= 0.05 and abs(true.y) <= 0.03


# ---------- 넓은 쪽으로 가 보고 다시 둘러보기 (4m × 4m 방 어디서든) ----------


def _search_without_marker(home: HomeReturn, open_of, cfg: HomeConfig, pose: Pose) -> float:
    """마커 없이 한 바퀴 둘러보게 한다. open_of(theta) = 그 방향 앞 빈 거리 (None이면 모름)."""
    now = 0.0
    theta = pose.theta
    while home.state is HomeState.SEARCH and now < 60:
        now += DT
        open_m = open_of(theta)
        reading = ObstacleReading(
            stamp=now, left_m=None, center_m=open_m, right_m=None, unknown_ratio=0.0
        )
        cmd = home.update(Pose(pose.x, pose.y, theta), NEVER, reading, now)
        theta = wrap_angle(theta + cmd.angular_radps * DT)
    return now


def test_not_found_without_memory_goes_toward_open_side():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    # 왼쪽(+90°) 쪽만 1.5m 비었고 나머지는 0.5m에 벽
    _search_without_marker(
        home, lambda t: 1.5 if abs(wrap_angle(t - math.pi / 2)) < 0.3 else 0.5, cfg, Pose()
    )
    assert home.state is HomeState.EXPLORE
    assert home._explore_heading == pytest.approx(math.pi / 2, abs=0.3)
    assert home._explore_dist == pytest.approx(cfg.explore_m)


def test_widest_heading_takes_the_middle_of_open_directions():
    from car.home_return import _widest_heading

    samples = [(math.radians(a), 2.0 if 0 <= a <= 90 else 0.6) for a in range(-180, 180, 30)]
    heading, open_m = _widest_heading(samples)
    assert math.degrees(heading) == pytest.approx(45, abs=1) and open_m == 2.0


def test_boxed_in_gives_up():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    _search_without_marker(home, lambda t: 0.6, cfg, Pose())  # 사방 0.6m에 벽
    assert home.state is HomeState.LOST and home.finish_reason == "not_found"


def test_explore_drives_then_looks_again_and_stops_at_obstacle():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    _search_without_marker(home, lambda t: 2.0, cfg, Pose())
    assert home.state is HomeState.EXPLORE
    heading = home._explore_heading
    at = Pose(0.0, 0.0, heading)
    cmd = home.update(at, NEVER, clear(100.0), 100.0)
    assert cmd.linear_mps > 0  # 그쪽을 보고 있으면 바로 간다
    moved = Pose(0.3 * math.cos(heading), 0.3 * math.sin(heading), heading)
    cmd = home.update(moved, NEVER, clear(100.1, center=0.35), 100.1)
    assert cmd.is_stop and home.state is HomeState.SEARCH  # 막히면 거기서 다시 둘러본다


def test_marker_seen_while_exploring_settles():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    _search_without_marker(home, lambda t: 2.0, cfg, Pose())
    t = 100.0
    home.update(Pose(0.0, 0.0, home._explore_heading), NEVER, clear(t), t)
    home.update(Pose(0.1, 0.0, home._explore_heading), t + 0.1, clear(t + 0.2), t + 0.2)
    assert home.state is HomeState.SETTLE


def test_explores_at_most_max_times():
    cfg = HomeConfig(max_explores=1)
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=False)
    _search_without_marker(home, lambda t: 2.0, cfg, Pose())
    assert home.state is HomeState.EXPLORE
    home._begin_search(0.0, 1.0, fallback=False)  # 가 봤는데
    _search_without_marker(home, lambda t: 2.0, cfg, Pose())  # 또 안 보임
    assert home.finish_reason == "not_found"


@pytest.mark.parametrize(
    "start",
    [Pose(3.4, 1.6, 0.5), Pose(3.4, -1.6, -2.0), Pose(3.3, 0.0, 1.5)],
    ids=["far-corner-left", "far-corner-right", "opposite-wall"],
)
def test_finds_home_from_far_side_of_room_without_memory(start):
    """4m 방 반대편 구석에서 켰다(기억 없음). 마커가 3m까지만 보여도 넓은 쪽으로 나와 찾는다."""
    home, true = _simulate(
        start, slip=0.9, turn_slip=1.1, docked=False, view_m=3.0, room=True, steps=3000
    )
    assert home.state is HomeState.DOCKED, home.finish_reason
    assert abs(true.x) <= 0.05 and abs(true.y) <= 0.03


def test_heading_trim_turns_a_little_further_right():
    """주차 뒤 차 앞이 왼쪽으로 기울면 heading_trim만큼 오른쪽(시계 방향)으로 더 돌아 선다."""
    cfg = HomeConfig(heading_trim_rad=math.radians(5))
    home = _home_in(HomeState.TURN, cfg)
    # 벽(π)에서 왼쪽으로 돌아 -π → … → -15° 쪽에서 다가온다. -10°는 아직 5° 덜 돌았다
    home.update(Pose(cfg.back_m, 0.0, math.radians(-10)), NEVER, None, 10.1)
    assert home.state is HomeState.TURN
    home.update(Pose(cfg.back_m, 0.0, math.radians(-5)), NEVER, None, 10.2)
    assert home.state is HomeState.BACK
    cmd = home.update(Pose(0.2, 0.0, math.radians(-5)), NEVER, None, 10.3)
    assert cmd.angular_radps == pytest.approx(0)  # 뒤로 가며 -5°를 지킨다


def test_leave_dock_drives_out_first_without_spinning():
    """집이라고 믿는데 앱에서 집 가기 → 돌지 않고 앞으로 입구까지 나온 뒤 마커로 다시 잡는다."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, pose=Pose(), leave_dock=True)
    assert home.relocalize  # 기억은 믿지 않는다
    cmd = home.update(Pose(), NEVER, clear(0.1), 0.1)
    assert home.state is HomeState.TO_ENTRY
    assert cmd.linear_mps > 0 and cmd.angular_radps == 0  # 방 쪽으로 곧장


def test_moved_by_hand_after_power_on_still_parks():
    """주차 자리에서 켰다고 믿는데 실제로는 손으로 옮겨 방 가운데에 있다 → 나가 보고 찾아서 주차."""
    home, true = _simulate_leave_dock(Pose(1.3, -0.4, 0.6))
    assert home.state is HomeState.DOCKED, home.finish_reason
    assert abs(true.x) <= 0.05 and abs(true.y) <= 0.03


def _simulate_leave_dock(start: Pose):
    tracker = HomeTracker(start_docked=True)
    marker = tracker.dock_marker
    home = HomeReturn()
    now = 100.0
    home.start(now, tracker.pose_known, tracker.last_fix_at, tracker.pose, leave_dock=True)
    if home.relocalize:
        tracker.relocalize()
    true = start
    for _ in range(3000):
        x, y = true.to_car(marker.x, marker.y)
        if home.needs_marker and 0.15 <= x <= 2.5 and abs(math.atan2(y, x)) <= math.radians(35):
            tracker.observe(sighting_from_pose(true, marker, now))
        cmd = home.update(tracker.pose, tracker.last_fix_at, clear(now), now)
        if not home.active:
            break
        tracker.advance(cmd.linear_mps, cmd.side_mps, cmd.angular_radps, DT)
        mid = true.theta + cmd.angular_radps * DT / 2
        c, s = math.cos(mid), math.sin(mid)
        true = Pose(
            true.x + (cmd.linear_mps * c - cmd.side_mps * s) * DT,
            true.y + (cmd.linear_mps * s + cmd.side_mps * c) * DT,
            wrap_angle(true.theta + cmd.angular_radps * DT),
        )
        now += DT
    return home, true


def test_house_frame_close_ahead_does_not_block_leaving():
    """주차 자리에서 나올 때 앞 20cm의 하우스 바닥 틀은 무시하고 천천히 나온다."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, pose=Pose(), leave_dock=True)
    cmd = home.update(Pose(), NEVER, clear(0.1, center=0.21), 0.1)
    assert home.state is HomeState.TO_ENTRY
    assert cmd.linear_mps == pytest.approx(cfg.approach_mps)
    # 하우스 안이어도 30cm보다 먼 장애물은 막힘으로 본다 → 옆은 하우스 벽이라 비키지 않고
    # 바로 뒤의 주차 자리로 다시 들어간다 (2026-12-16)
    cmd = home.update(Pose(0.1, 0.0, 0.0), NEVER, clear(0.2, center=0.35), 0.2)
    assert home.state is HomeState.BACK
    assert cmd.linear_mps < 0


def test_close_obstacle_outside_house_is_not_ignored():
    """하우스 틀 무시(30cm)는 하우스 안에서만. 밖에서는 가까운 장애물도 막힘으로 보고 비켜 간다."""
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, clear(0.0, center=0.21), 0.0)
    assert home.state is HomeState.SIDESTEP


def test_sidestep_prefers_entry_side_then_returns_to_entry():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    # 벽을 보고 선 차가 집 기준 y=+0.15에 있다 → 입구(y=0)는 차의 왼쪽 앞
    pose = Pose(1.5, 0.15, FACING_WALL)
    cmd = home.update(pose, NEVER, clear(0.0, center=0.30), 0.0)
    assert home.state is HomeState.SIDESTEP and cmd.side_mps > 0  # 왼쪽(+)으로
    # 앞이 뚫리고 여유만큼 더 가면 비키기를 끝내고 다시 입구 쪽으로 간다
    t = 0.1
    while home.state is HomeState.SIDESTEP and t < 5:
        home.update(pose, NEVER, clear(t), t)
        t += 0.1
    assert home.state is HomeState.TO_ENTRY


def test_sidestep_pauses_without_obstacle_data():
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, clear(0.0, center=0.30), 0.0)
    cmd = home.update(Pose(1.5, 0.0, FACING_WALL), NEVER, None, 0.1)
    assert cmd.is_stop and cmd.reason == "no_data" and home.state is HomeState.SIDESTEP


def test_cannot_sidestep_goes_near_marker_and_aligns_there():
    """2026-12-16 사용자 결정: 비켜 가지도 못하면 입구를 고집하지 않고, 그 자리에서 벽(마커)을 보고
    서서 잰 뒤 마커를 보며 다가가 맞춘다 (조금 틀어져도 됨)."""
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    pose = Pose(1.2, 0.10, FACING_WALL)
    walls = clear(0.0, center=0.30, left=0.2, right=0.2)  # 앞·양옆 다 막힘
    home.update(pose, NEVER, walls, 0.0)
    assert home.near_mode
    assert home.state is HomeState.SETTLE  # 이미 벽을 보고 있다 → 서서 잰다
    fix = cfg.settle_s + cfg.measure_s + 0.05
    home.update(pose, fix, clear(fix), fix)
    assert home.state is HomeState.APPROACH  # 입구가 멀어도 다시 입구로 가지 않는다
    # 좌우 10cm(near_lateral_m 15cm 안)면 앞으로 가면서 좌우를 같이 맞춘다
    cmd = home.update(pose, fix, clear(fix), fix + 0.1)
    assert cmd.linear_mps > 0 and cmd.side_mps != 0 and cmd.reason == "approach"
    # 하지만 돌기는 좌우 4cm 안에서만
    at_turn = Pose(cfg.back_m, 0.10, FACING_WALL)
    home.update(at_turn, fix + 0.2, clear(fix + 0.2), fix + 0.2)
    assert home.state is HomeState.APPROACH
    home.update(Pose(cfg.back_m, 0.01, FACING_WALL), fix + 0.3, clear(fix + 0.3), fix + 0.3)
    assert home.state in (HomeState.TURN, HomeState.BACK)


def test_near_mode_far_off_sideways_aligns_before_moving():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    pose = Pose(2.0, 0.17, FACING_WALL)  # 입구 쪽 방향은 6° (돌지 않고 막힘을 봄)
    home.update(pose, NEVER, clear(0.0, center=0.30, left=0.2, right=0.2), 0.0)
    fix = cfg.settle_s + cfg.measure_s + 0.05
    home.update(pose, fix, clear(fix), fix)
    cmd = home.update(pose, fix, clear(fix), fix + 0.1)
    assert cmd.linear_mps == pytest.approx(0) and cmd.reason == "align"


def test_near_mode_stops_for_obstacle_before_turn_point_only():
    cfg = HomeConfig()
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    pose = Pose(1.2, 0.0, FACING_WALL)
    home.update(pose, NEVER, clear(0.0, center=0.30, left=0.2, right=0.2), 0.0)
    fix = cfg.settle_s + cfg.measure_s + 0.05
    home.update(pose, fix, clear(fix), fix)
    # 돌기 지점 너머(벽·하우스 틀)는 무시: 5cm 남았는데 35cm 앞
    near_turn = Pose(cfg.back_m + 0.05, 0.0, FACING_WALL)
    cmd = home.update(near_turn, fix, clear(fix, center=0.35), fix + 0.1)
    assert cmd.linear_mps > 0
    # 돌기 지점 앞의 장애물이면 끝낸다
    home.update(pose, fix, clear(fix, center=0.30), fix + 0.2)
    assert home.state is HomeState.BLOCKED and home.finish_reason == "obstacle"


def test_sidesteps_are_limited_then_near_mode():
    cfg = HomeConfig(max_sidesteps=1)
    home = HomeReturn(cfg)
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    pose = Pose(1.5, 0.0, FACING_WALL)
    home.update(pose, NEVER, clear(0.0, center=0.30), 0.0)
    assert home.state is HomeState.SIDESTEP
    t = 0.1
    while home.state is HomeState.SIDESTEP and t < 10:  # 끝까지 비켜도 안 뚫림
        home.update(pose, NEVER, clear(t, center=0.30), t)
        t += 0.1
    assert home.state is HomeState.TO_ENTRY
    home.update(pose, NEVER, clear(t, center=0.30), t)  # 또 막힘 → 기회가 없다
    assert home.near_mode and home.state is not HomeState.SIDESTEP


def test_start_resets_sidestep_and_near_mode():
    home = HomeReturn()
    home.start(0.0, pose_known=True, last_fix_at=0.0)
    home.update(Pose(1.2, 0.0, FACING_WALL), NEVER, clear(0.0, center=0.3, left=0.2, right=0.2), 0)
    assert home.near_mode
    home.start(1.0, pose_known=True, last_fix_at=1.0)
    assert not home.near_mode and home.blocked_at_m is None
    assert home.state is HomeState.TO_ENTRY


def test_stage_message_for_sidestep():
    assert stage_message(HomeState.SIDESTEP) == "장애물을 옆으로 비켜 가는 중"


def test_finish_state_docked_is_arrived_for_the_sound():
    """집에 들어가면 arrived → 소리 안내가 "도착" 소리를 낸다 (idle은 소리 없음)."""
    assert finish_state("docked") == "arrived"
    assert finish_state("obstacle") == "stopped"
    assert finish_state("not_found") == "idle"
    assert finish_state("stopped") == "idle"
