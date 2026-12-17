"""object_approach 테스트. 실제 차·카메라 없이 가짜 물건 위치와 장애물 거리로 확인한다."""

import math

import pytest

from car.object_approach import (
    ObjectApproach,
    ObjectApproachConfig,
    ObjectApproachState,
    ObjectSighting,
    finish_status,
)
from car.obstacle_sensor import ObstacleReading

# 예시 차: 렌즈는 차 중심 앞 10cm, 팔 받침 앞면은 5cm. 서는 자리 = 물건이 차 중심 앞 32cm
# (받침 앞 27cm).
CONFIG = ObjectApproachConfig(lens_x_m=0.10, arm_base_x_m=0.05)
STOP_X = 0.32


def seen(x: float, y: float = 0.0, stamp: float = 0.0) -> ObjectSighting:
    return ObjectSighting(x_m=x, y_m=y, stamp=stamp)


def clear(stamp: float, center: float | None = None) -> ObstacleReading:
    return ObstacleReading(
        stamp=stamp, left_m=None, center_m=center, right_m=None, unknown_ratio=0.0
    )


def started(now: float = 0.0) -> ObjectApproach:
    approach = ObjectApproach(CONFIG)
    approach.start(now)
    return approach


def test_config_needs_object_far_enough_from_lens_when_measuring():
    with pytest.raises(ValueError, match="lens"):
        ObjectApproachConfig(lens_x_m=0.30, arm_base_x_m=0.05)  # 다시 잴 때 렌즈에서 24cm


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_from_base_m": 0.40},  # 팔이 안 닿음
        {"drive_mps": 0.5},
        {"final_mps": 0.0},
        {"aligned_rad": math.radians(20)},  # 제자리 회전 기준보다 큼
        {"settle_s": 0.0},
        {"min_turn_radps": 0.0},
        {"min_turn_radps": 0.5},  # 최대(0.4)보다 큼
        {"lens_x_m": -0.1},
        {"lens_x_m": 0.40, "arm_base_x_m": 0.10},  # 서면 물건이 렌즈 뒤
    ],
)
def test_invalid_config_is_rejected(kwargs):
    base = {"lens_x_m": 0.10, "arm_base_x_m": 0.05}
    with pytest.raises(ValueError):
        ObjectApproachConfig(**{**base, **kwargs})


def test_not_started_stays_still():
    approach = ObjectApproach(CONFIG)

    command = approach.update(seen(1.0), clear(0.0), now=0.0)

    assert command.is_stop
    assert approach.state is ObjectApproachState.IDLE


def test_object_straight_ahead_drives_forward():
    approach = started()

    command = approach.update(seen(1.0), clear(0.0), now=0.1)

    assert command.reason == "approach"
    assert command.linear_mps == pytest.approx(CONFIG.drive_mps)
    assert command.side_mps == 0.0
    assert command.angular_radps == 0.0
    assert approach.state is ObjectApproachState.DRIVE


def test_object_far_to_the_left_turns_in_place_left():
    approach = started()

    command = approach.update(seen(0.8, 0.4), clear(0.0), now=0.1)  # 약 27° 왼쪽

    assert command.reason == "turn"
    assert command.linear_mps == 0.0
    assert command.angular_radps > 0  # 왼쪽 +


def test_keeps_turning_until_aligned_before_driving():
    approach = started()
    slightly_left = seen(1.0, math.tan(math.radians(6)) * 1.0, stamp=0.1)  # 6°: 3°보다 큼

    first = approach.update(slightly_left, clear(0.1), now=0.1)
    aligned = approach.update(seen(1.0, 0.0, stamp=0.2), clear(0.2), now=0.2)

    assert first.reason == "turn"
    assert first.linear_mps == 0.0
    assert aligned.reason == "approach"


def test_small_turn_in_place_is_fast_enough_to_move_the_wheels():
    # 2026-12-04 실물: 8.5° 틀어짐 → 0.22rad/s로는 바퀴가 40초 동안 거의 안 돌았다
    approach = started()
    slightly_left = seen(1.0, 0.15, stamp=0.1)
    slightly_right = seen(1.0, -0.06, stamp=0.2)

    left = approach.update(slightly_left, clear(0.1), now=0.1)
    right = approach.update(slightly_right, clear(0.2), now=0.2)

    assert left.angular_radps == pytest.approx(CONFIG.min_turn_radps)
    assert right.angular_radps == pytest.approx(-CONFIG.min_turn_radps)


def test_full_approach_stops_measures_then_sidesteps_and_creeps_in():
    approach = started()
    # 남은 거리 0.25m 안에 들어오면 멈추고 다시 잰다
    settle = approach.update(seen(STOP_X + 0.24, stamp=1.0), clear(1.0), now=1.0)
    assert settle.is_stop and settle.reason == "settle"
    assert approach.state is ObjectApproachState.SETTLE

    # 멈춘 뒤 0.5초 지나 잰 위치: 앞으로 0.20m, 왼쪽 0.03m 남음
    first = approach.update(seen(STOP_X + 0.20, 0.03, stamp=1.5), None, now=1.5)
    assert first.reason == "final_side"
    assert first.side_mps == pytest.approx(CONFIG.final_mps)
    assert first.linear_mps == 0.0

    # 옆걸음 0.03 / 0.05 = 0.6초, 그다음 앞으로 0.20 / 0.05 = 4초
    forward = approach.update(None, None, now=1.5 + 0.7)
    assert forward.reason == "final_forward"
    assert forward.linear_mps == pytest.approx(CONFIG.final_mps)

    still_going = approach.update(None, None, now=1.5 + 0.6 + 3.9)
    done = approach.update(None, None, now=1.5 + 0.6 + 4.05)
    assert still_going.reason == "final_forward"
    assert done.is_stop and done.reason == "arrived"
    assert approach.state is ObjectApproachState.ARRIVED


def test_settle_ignores_positions_measured_while_still_shaking():
    approach = started()
    approach.update(seen(STOP_X + 0.20, stamp=1.0), clear(1.0), now=1.0)

    shaky = approach.update(seen(STOP_X + 0.20, stamp=1.2), None, now=1.6)  # 멈춘 지 0.2초에 잰 값

    assert shaky.reason == "settle"
    assert approach.state is ObjectApproachState.SETTLE


def test_small_lateral_offset_is_not_corrected():
    approach = started()
    approach.update(seen(STOP_X + 0.10, stamp=1.0), clear(1.0), now=1.0)

    command = approach.update(seen(STOP_X + 0.10, 0.01, stamp=1.5), None, now=1.5)

    assert command.reason == "final_forward"  # 1cm는 팔이 맞춘다


def test_object_too_far_sideways_at_measure_point_gives_up():
    approach = started()
    approach.update(seen(STOP_X + 0.10, stamp=1.0), clear(1.0), now=1.0)

    command = approach.update(seen(STOP_X + 0.10, 0.20, stamp=1.5), None, now=1.5)

    assert command.is_stop
    assert approach.state is ObjectApproachState.BLOCKED
    assert approach.finish_reason == "out_of_range"


def test_object_beside_the_car_turns_first_instead_of_giving_up():
    # 2026-12-17 실물: 360° 찾기로 차 옆(앞 23cm·왼쪽 79cm)에서 찾은 리모컨을 돌기 전에
    # "거의 다 옴"으로 보고 옆걸음 상한에 걸려 바로 포기했다
    approach = started()

    command = approach.update(seen(0.23, 0.79, stamp=0.1), clear(0.1), now=0.1)

    assert command.reason == "turn"
    assert command.angular_radps > 0  # 왼쪽으로 돈다
    assert approach.state is ObjectApproachState.ALIGN


def test_after_turning_toward_side_object_it_drives_then_settles():
    approach = started()
    approach.update(seen(0.23, 0.79, stamp=0.1), clear(0.1), now=0.1)

    # 돈 뒤에는 물건이 앞 약 0.82m에 보인다
    drive = approach.update(seen(0.82, 0.0, stamp=2.0), clear(2.0), now=2.0)
    settle = approach.update(seen(STOP_X + 0.20, 0.0, stamp=5.0), clear(5.0), now=5.0)

    assert drive.reason == "approach"
    assert settle.reason == "settle"


def test_short_gap_waits_and_long_gap_is_lost():
    approach = started()
    approach.update(seen(1.0, stamp=0.0), clear(0.0), now=0.0)

    waiting = approach.update(None, clear(1.0), now=1.0)
    lost = approach.update(None, clear(1.6), now=1.6)

    assert waiting.is_stop and waiting.reason == "wait"
    assert lost.is_stop and lost.reason == "lost"
    assert approach.state is ObjectApproachState.LOST


def test_old_sighting_counts_as_not_seen():
    approach = started()

    command = approach.update(seen(1.0, stamp=0.0), clear(1.0), now=1.0)

    assert command.reason == "wait"


def test_other_obstacle_in_front_of_object_stops():
    approach = started()
    # 물건은 렌즈에서 0.90m, 길 위 장애물은 0.35m: 물건이 아니다
    command = approach.update(seen(1.0, stamp=0.0), clear(0.0, center=0.35), now=0.0)

    assert command.is_stop
    assert approach.state is ObjectApproachState.BLOCKED
    assert approach.finish_reason == "obstacle"


def test_the_object_itself_is_not_treated_as_an_obstacle():
    approach = started()
    # 컵처럼 높이가 있는 물건은 깊이 카메라에 장애물로도 잡힌다 (렌즈에서 0.55m)
    command = approach.update(seen(0.65, stamp=0.0), clear(0.0, center=0.55), now=0.0)

    assert command.reason == "approach"


def test_far_obstacle_in_front_of_object_does_not_stop_yet():
    approach = started()

    command = approach.update(seen(1.5, stamp=0.0), clear(0.0, center=0.80), now=0.0)

    assert command.reason == "approach"


def test_missing_obstacle_data_waits_without_driving():
    approach = started()

    command = approach.update(seen(1.0, stamp=0.0), None, now=0.0)

    assert command.is_stop and command.reason == "no_data"
    assert approach.state is ObjectApproachState.DRIVE


def test_stop_wins_at_any_time():
    approach = started()
    approach.update(seen(1.0, stamp=0.0), clear(0.0), now=0.0)

    approach.stop()
    command = approach.update(seen(1.0, stamp=0.1), clear(0.1), now=0.1)

    assert command.is_stop
    assert approach.state is ObjectApproachState.IDLE
    assert approach.finish_reason == "stopped"


def test_stop_also_ends_the_blind_final_move():
    approach = started()
    approach.update(seen(STOP_X + 0.20, stamp=1.0), clear(1.0), now=1.0)
    approach.update(seen(STOP_X + 0.20, stamp=1.5), None, now=1.5)

    approach.stop()

    assert approach.update(None, None, now=1.6).is_stop


def test_time_limit_stops():
    approach = started()

    command = approach.update(seen(1.0, stamp=40.0), clear(40.0), now=40.0)

    assert command.is_stop
    assert approach.state is ObjectApproachState.TIME_LIMIT


def test_arm_base_behind_car_center_is_allowed():
    # 실제 차: 팔 받침 축이 차 중심 뒤 3cm (#136 floor_map) → 물건은 차 중심 앞 24cm에 선다
    config = ObjectApproachConfig(lens_x_m=0.09, arm_base_x_m=-0.03)

    assert config.stop_x_m == pytest.approx(0.24)
    assert config.measure_from_lens_m == pytest.approx(0.40)


def test_active_only_between_start_and_finish():
    approach = ObjectApproach(CONFIG)
    assert not approach.active

    approach.start(0.0)
    assert approach.active

    approach.stop()
    assert not approach.active


def test_finish_status_tells_phone_what_happened():
    assert finish_status("arrived") == ("arrived", "물건 앞에 왔어요")
    assert finish_status("obstacle")[0] == "stopped"
    assert finish_status("something_new")[0] == "idle"
