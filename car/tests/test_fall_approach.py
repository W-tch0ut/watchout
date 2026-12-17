"""fall_approach 테스트 (#46). 진짜 카메라 대신 가짜 사람 상자·관절과 장애물 거리를 쓴다."""

import numpy as np
import pytest

from car.fall_approach import FallApproach, FallApproachConfig, FallApproachState
from car.fall_judge import PoseObservation
from car.obstacle_sensor import ObstacleReading, OverheadSighting

STEP = 0.1


def person(u=320.0, width=200.0, stamp=0.0, head_x=None, head_conf=0.9):
    """누운 사람 상자 (화면 640 폭). head_x를 주면 코·눈·귀 관절을 그 가로 위치에 둔다."""
    box = (u - width / 2, 270.0, u + width / 2, 330.0)
    keypoints = None
    if head_x is not None:
        keypoints = np.zeros((17, 3))
        keypoints[:5] = (head_x, 300.0, head_conf)
    return PoseObservation(0.6, box, keypoints, stamp)


def ahead(stamp=0.0, center=None, overhead=None):
    return ObstacleReading(stamp, None, center, None, 0.0, overhead)


def started(config=None):
    approach = FallApproach(config)
    approach.start(0.0)
    return approach


def test_drives_straight_when_centered_and_far():
    approach = started()

    approach.update(person(), ahead(center=1.8), 0.0)
    cmd = approach.update(person(stamp=0.6), ahead(stamp=0.6, center=1.8), 0.6)

    assert cmd.linear_mps == pytest.approx(0.15)  # 0.5초쯤 걸려 다 올라간다
    assert cmd.angular_radps == 0.0
    assert approach.state is FallApproachState.DRIVING


def test_speeds_up_gently_from_standstill():
    approach = started()
    speeds = []
    for k in range(7):
        t = k * STEP
        speeds.append(approach.update(person(stamp=t), ahead(t, 1.8), t).linear_mps)

    assert speeds[0] == 0.0
    assert speeds[1] == pytest.approx(0.03)  # 1초에 0.3m/s씩
    assert speeds == sorted(speeds)
    assert speeds[-1] == pytest.approx(0.15)


def test_short_miss_keeps_driving_toward_last_person():
    approach = started()
    for k in range(6):
        t = k * STEP
        approach.update(person(stamp=t), ahead(t, 1.8), t)

    cmd = approach.update(None, ahead(0.8, 1.8), 0.8)  # 0.3초 놓침: 서지 않는다

    assert cmd.linear_mps == pytest.approx(0.15)
    assert cmd.angular_radps == 0.0
    assert cmd.reason == "coast"
    cmd = approach.update(None, ahead(1.1, 1.8), 1.1)  # 0.6초 놓침: 선다
    assert cmd.is_stop


def test_short_miss_does_not_turn_blind():
    approach = started()
    approach.update(person(u=100), ahead(0.0, 1.8), 0.0)  # 많이 틀어져 돌던 중

    cmd = approach.update(None, ahead(0.2, 1.8), 0.2)

    assert cmd.is_stop


def test_keeps_going_while_depth_sees_nothing():
    approach = started()

    approach.update(person(), ahead(center=None), 0.0)
    cmd = approach.update(person(stamp=0.2), ahead(0.2, None), 0.2)  # 2m보다 멀면 못 잰다

    assert cmd.linear_mps > 0


def test_arrives_one_meter_in_front():
    approach = started()

    cmd = approach.update(person(), ahead(center=0.98), 0.0)

    assert cmd.is_stop
    assert approach.state is FallApproachState.ARRIVED


def test_aims_at_head_when_visible():
    approach = started()
    # 몸은 가운데, 머리는 화면 왼쪽(약 +22°) → 머리 쪽으로 제자리에서 돈다
    lying = person(u=320, width=440, head_x=110)

    cmd = approach.update(lying, ahead(center=1.8), 0.0)

    assert approach.bearing_deg(lying) == pytest.approx((320 - 110) * 66 / 640)
    assert cmd.linear_mps == 0.0
    assert cmd.angular_radps > 0  # 왼쪽 +


def test_falls_back_to_body_center_without_head():
    approach = FallApproach()
    unsure_head = person(u=300, head_x=100, head_conf=0.2)  # 머리 확신도 낮음

    assert approach.head_x(unsure_head) is None
    assert approach.aim_x(unsure_head) == pytest.approx(300)
    assert approach.aim_x(person(u=300)) == pytest.approx(300)  # 관절 없음


def test_head_x_averages_confident_points():
    lying = person(head_x=200)
    lying.keypoints[3] = (260.0, 300.0, 0.9)  # 귀 하나만 다른 곳

    assert FallApproach().head_x(lying) == pytest.approx((200 * 4 + 260) / 5)


def test_turns_in_place_when_far_off_center():
    approach = started()

    cmd = approach.update(person(u=100), ahead(center=1.8), 0.0)  # 왼쪽으로 약 23°

    assert cmd.linear_mps == 0.0
    assert cmd.angular_radps > 0
    assert approach.state is FallApproachState.DRIVING


def test_small_offset_steers_while_driving():
    approach = started()

    approach.update(person(u=360), ahead(center=1.8), 0.0)
    cmd = approach.update(person(u=360, stamp=0.2), ahead(0.2, 1.8), 0.2)  # 오른쪽으로 약 4°

    assert cmd.linear_mps > 0
    assert cmd.angular_radps < 0


def test_overhead_obstacle_ahead_stops():
    approach = started()
    overhead = OverheadSighting(0.30, 0.2, -0.2, 0.7)

    approach.update(person(), ahead(overhead=overhead), 0.0)

    assert approach.state is FallApproachState.BLOCKED


def test_waits_without_obstacle_data():
    approach = started()

    cmd = approach.update(person(), None, 0.0)

    assert cmd.is_stop
    assert approach.state is FallApproachState.DRIVING


def test_short_gap_waits_then_lost():
    approach = started()
    approach.update(person(), ahead(), 0.0)

    cmd = approach.update(None, ahead(1.0), 1.0)
    assert cmd.is_stop
    assert approach.state is FallApproachState.DRIVING

    approach.update(None, ahead(1.6), 1.6)
    assert approach.state is FallApproachState.LOST


def test_stale_person_counts_as_not_seen():
    approach = started()

    cmd = approach.update(person(stamp=0.0), ahead(1.0), 1.0)

    assert cmd.is_stop


def test_distance_limit_from_speed_times_time():
    approach = started(FallApproachConfig(max_distance_m=0.3))
    t = 0.0
    while approach.state is FallApproachState.DRIVING and t < 5.0:
        approach.update(person(stamp=t), ahead(t), t)
        t += STEP

    assert approach.state is FallApproachState.DISTANCE_LIMIT
    assert approach.driven_m == pytest.approx(0.3, abs=0.02)


def test_turning_does_not_count_as_distance():
    approach = started()
    for k in range(20):
        t = k * STEP
        approach.update(person(u=100, stamp=t), ahead(t), t)

    assert approach.driven_m == 0.0


def test_time_limit():
    approach = started(FallApproachConfig(max_run_s=1.0))

    approach.update(person(stamp=1.0), ahead(1.0), 1.0)

    assert approach.state is FallApproachState.TIME_LIMIT


def test_stop_ends_and_ignores_updates():
    approach = started()

    approach.stop()
    cmd = approach.update(person(), ahead(), 0.1)

    assert cmd.is_stop
    assert approach.state is FallApproachState.STOPPED
    assert approach.finished


@pytest.mark.parametrize(
    "kwargs",
    [
        {"arrive_distance_m": 0.4},  # 장애물 멈춤(0.40m)보다 멀어야 한다
        {"drive_mps": 0.25},  # 팔을 든 채라 0.20m/s 넘게는 안 된다
        {"aligned_deg": 10.0, "turn_in_place_deg": 10.0},
        {"min_head_keypoint": 1.5},
        {"max_run_s": 0.0},
        {"miss_grace_s": 1.5},  # 놓침(1.5초)보다 짧아야 한다
        {"accel_mps2": 0.0},
    ],
)
def test_config_rejects_bad_values(kwargs):
    with pytest.raises(ValueError):
        FallApproachConfig(**kwargs)
