import math

import pytest

from car.candidate_check import (
    FloorCandidate,
    is_verified,
    look_goal,
    merge_candidates,
    to_car,
    to_floor,
)
from car.object_memory import OdomPose


def pose(x=0.0, y=0.0, yaw_deg=0.0):
    return OdomPose(x_m=x, y_m=y, yaw_rad=math.radians(yaw_deg), stamp=0.0)


def test_floor_and_car_coordinates_round_trip():
    here = pose(1.0, -0.5, 120.0)

    floor = to_floor(0.8, 0.3, here)

    assert to_car(*floor, here) == pytest.approx((0.8, 0.3))


def test_object_seen_after_car_turned_left_is_found_on_the_floor():
    # 차가 왼쪽 90°를 보고 있을 때 앞 1m → 바닥에서는 처음 방향의 왼쪽 1m
    assert to_floor(1.0, 0.0, pose(yaw_deg=90.0)) == pytest.approx((0.0, 1.0), abs=1e-9)


def test_same_object_seen_twice_is_merged_and_best_first():
    candidates = [
        FloorCandidate(1.0, 0.0, 0.45),
        FloorCandidate(-0.5, 1.2, 0.54),  # 다른 물건 (재킷)
        FloorCandidate(1.1, 0.1, 0.40),  # 같은 인형, 다른 방향에서
    ]

    merged = merge_candidates(candidates)

    assert merged == [FloorCandidate(-0.5, 1.2, 0.54), FloorCandidate(1.0, 0.0, 0.45, views=2)]


def test_look_goal_stops_short_so_the_object_is_in_front_to_look_at():
    # 물건 앞 1.5m, 차 노드는 물건을 0.21m 앞에 세운다 → 0.85m 앞에 서려면 0.64m 당긴 점
    goal = look_goal(1.5, 0.0, look_from_m=0.85, stop_x_m=0.21)

    assert goal == pytest.approx((0.86, 0.0))


def test_look_goal_keeps_the_direction():
    goal = look_goal(1.0, 1.0, look_from_m=0.85, stop_x_m=0.21)

    assert math.atan2(goal[1], goal[0]) == pytest.approx(math.radians(45.0))
    assert math.hypot(*goal) == pytest.approx(math.hypot(1.0, 1.0) - 0.64)


def test_look_goal_none_when_already_close():
    assert look_goal(0.8, 0.0, look_from_m=0.85, stop_x_m=0.21) is None


def test_is_verified_needs_enough_good_frames():
    assert is_verified([0.6, 0.55, 0.5, 0.2])
    assert not is_verified([0.6, 0.55, 0.45, 0.3])
