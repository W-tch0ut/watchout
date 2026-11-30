"""approach_policy 테스트. 가짜 사람 후보와 장애물 거리로 다가가기 판단을 확인한다."""

import math

import pytest

from car.approach_policy import (
    ApproachConfig,
    ApproachState,
    NearestPersonSelector,
    PersonApproach,
)
from car.obstacle_sensor import ObstacleReading
from car.person_detector import PersonBox
from car.person_target import PersonTarget

NOW = 10.0
BOX = PersonBox(x0=300, y0=0, x1=340, y1=200, score=0.9)


def person(distance_m, bearing_deg=0.0, stamp=NOW, height=200.0):
    box = PersonBox(x0=300, y0=0, x1=340, y1=height, score=0.9)
    return PersonTarget(
        bearing_rad=math.radians(bearing_deg), distance_m=distance_m, box=box, stamp=stamp
    )


def obstacle(center_m=None, stamp=NOW, left_m=None, right_m=None):
    return ObstacleReading(
        stamp=stamp, left_m=left_m, center_m=center_m, right_m=right_m, unknown_ratio=0.99
    )


def started(**config) -> PersonApproach:
    approach = PersonApproach(ApproachConfig(**config))
    approach.start(NOW)
    return approach


def test_does_not_move_before_start():
    command = PersonApproach().update([person(2.0)], obstacle(), NOW)

    assert command.is_stop
    assert command.reason == "idle"


def test_drives_straight_to_far_person():
    command = started().update([person(2.0)], obstacle(2.0), NOW)

    assert command.linear_mps == pytest.approx(0.15)
    assert command.angular_radps == 0.0
    assert command.reason == "approach"


def test_slows_down_near_person():
    approach = started()

    far = approach.update([person(0.9)], obstacle(), NOW)
    near = approach.update([person(0.7)], obstacle(), NOW)

    assert 0 < near.linear_mps < far.linear_mps < 0.15


def test_arrives_and_stays_stopped():
    approach = started()

    arrived = approach.update([person(0.6)], obstacle(0.6), NOW)
    later = approach.update([person(1.5)], obstacle(1.5), NOW + 1)

    assert arrived.is_stop
    assert arrived.reason == "arrived"
    assert later.reason == "arrived"
    assert approach.state is ApproachState.ARRIVED


def test_turns_toward_person_on_the_right():
    command = started().update([person(2.0, bearing_deg=10)], obstacle(), NOW)

    assert command.angular_radps < 0  # 오른쪽(시계 방향)으로 돈다
    assert command.linear_mps > 0


def test_turns_in_place_when_person_is_far_to_the_side():
    command = started().update([person(2.0, bearing_deg=-25)], obstacle(), NOW)

    assert command.linear_mps == 0.0
    assert command.angular_radps > 0  # 왼쪽으로 돈다
    assert command.reason == "turn"


def test_turning_speed_is_limited():
    command = started().update([person(2.0, bearing_deg=-60)], obstacle(), NOW)

    assert command.angular_radps == pytest.approx(0.5)


def test_small_direction_error_is_ignored():
    command = started().update([person(2.0, bearing_deg=2)], obstacle(), NOW)

    assert command.angular_radps == 0.0


def test_unknown_distance_only_turns():
    command = started().update([person(None, bearing_deg=10)], obstacle(), NOW)

    assert command.linear_mps == 0.0
    assert command.angular_radps < 0
    assert command.reason == "no_distance"


def test_obstacle_close_to_person_stops_forward_motion():
    # 장애물과 사람 거리가 비슷하면 사람 발일 수 있어서 비키지 않는다
    command = started(behind_margin_m=2.0).update([person(2.0, bearing_deg=8)], obstacle(0.35), NOW)

    assert command.linear_mps == 0.0
    assert command.reason == "obstacle"
    assert command.angular_radps != 0.0  # 제자리 방향 맞추기는 한다


def test_stops_everything_without_camera_data():
    command = started().update([person(2.0, bearing_deg=10)], None, NOW)

    assert command.is_stop
    assert command.reason == "no_data"


def test_waits_briefly_then_searches_toward_last_seen_side():
    approach = started()
    approach.update([person(2.0, bearing_deg=10)], obstacle(), NOW)

    waiting = approach.update([], obstacle(stamp=NOW + 0.3), NOW + 0.3)
    searching = approach.update([], obstacle(stamp=NOW + 1.0), NOW + 1.0)

    assert waiting.reason == "wait"
    assert waiting.is_stop
    assert searching.reason == "search"
    assert searching.linear_mps == 0.0
    assert searching.angular_radps < 0  # 마지막으로 본 오른쪽으로 돈다


def test_gives_up_after_search_timeout():
    approach = started(search_timeout_s=5.0)

    command = approach.update([], obstacle(stamp=NOW + 6), NOW + 6)

    assert command.is_stop
    assert command.reason == "lost"
    assert approach.state is ApproachState.LOST


def test_old_person_sightings_are_ignored():
    approach = started()

    command = approach.update([person(2.0, stamp=NOW - 1.0)], obstacle(), NOW + 0.1)

    assert command.reason == "wait"


def test_user_stop_wins():
    approach = started()

    approach.stop()
    command = approach.update([person(2.0)], obstacle(), NOW)

    assert command.is_stop
    assert command.reason == "user_stop"


def test_stops_after_max_run_time():
    approach = started(max_run_s=5.0)

    command = approach.update([person(2.0, stamp=NOW + 6)], obstacle(stamp=NOW + 6), NOW + 6)

    assert command.reason == "time_limit"


def test_nearest_selector_prefers_closest_measured_person():
    selector = NearestPersonSelector()
    far, near, unknown = person(2.0), person(1.0), person(None, height=400)

    assert selector.select([far, unknown, near]) is near


def test_nearest_selector_uses_biggest_box_when_no_distance():
    selector = NearestPersonSelector()
    small, big = person(None, height=100), person(None, height=300)

    assert selector.select([small, big]) is big
    assert selector.select([]) is None


def test_sidesteps_when_person_is_behind_obstacle():
    command = started().update([person(2.0)], obstacle(0.35, right_m=0.3), NOW)

    assert command.reason == "sidestep"
    assert command.side_mps == pytest.approx(0.10)  # 오른쪽이 막혀서 왼쪽(+)
    assert command.linear_mps == 0.0
    assert command.angular_radps == 0.0
    assert not command.is_stop


def test_sidesteps_toward_person_when_both_sides_are_open():
    command = started().update([person(2.0, bearing_deg=8)], obstacle(0.35), NOW)

    assert command.side_mps < 0  # 사람이 오른쪽 → 오른쪽(-)으로


def test_finishes_sidestep_even_if_person_is_briefly_lost():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    command = approach.update([], obstacle(0.35, stamp=NOW + 1), NOW + 1)

    assert command.reason == "sidestep"


def test_resumes_approach_after_path_clears():
    approach = started()
    # 30cm 안까지 다가간 장애물: 비키지 않으면 사각지대(blind_spot)로 볼 거리
    approach.update([person(2.0)], obstacle(0.28), NOW)
    approach.update([person(2.0, stamp=NOW + 1)], obstacle(None, stamp=NOW + 1), NOW + 1)

    t = NOW + 2.1  # 앞이 뚫린 뒤 11cm 더 감
    command = approach.update([person(2.0, stamp=t)], obstacle(None, stamp=t), t)

    assert command.reason == "approach"
    assert command.linear_mps > 0
    assert command.side_mps == 0.0


def test_gives_up_when_both_sides_blocked():
    approach = started()

    command = approach.update([person(2.0)], obstacle(0.35, left_m=0.3, right_m=0.4), NOW)

    assert command.is_stop
    assert command.reason == "blocked"
    assert approach.state is ApproachState.BLOCKED


def test_gives_up_when_path_never_clears():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    t = NOW + 3.0  # 30cm 비켜도 막힘
    command = approach.update([person(2.0, stamp=t)], obstacle(0.35, stamp=t), t)

    assert command.reason == "blocked"


def test_gives_up_after_too_many_sidesteps():
    approach = started(max_sidesteps=0)

    command = approach.update([person(2.0)], obstacle(0.35), NOW)

    assert command.reason == "blocked"


def test_user_stop_cancels_sidestep():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    approach.stop()
    command = approach.update([person(2.0)], obstacle(0.35), NOW + 0.1)

    assert command.is_stop
    assert command.reason == "user_stop"


def test_sidestep_pauses_without_camera_data():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    command = approach.update([person(2.0)], None, NOW + 0.1)

    assert command.is_stop
    assert command.reason == "no_data"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"behind_margin_m": -0.1},
        {"max_sidesteps": -1},
        {"arrive_distance_m": 1.0, "slow_distance_m": 1.0},
        {"max_linear_mps": 0.5},
        {"max_angular_radps": 1.0},
        {"search_angular_radps": 0.6, "max_angular_radps": 0.5},
        {"aligned_rad": 0.5, "turn_in_place_rad": 0.3},
        {"lost_wait_s": 5.0, "search_timeout_s": 5.0},
        {"turn_gain": 0.0},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        ApproachConfig(**kwargs)
