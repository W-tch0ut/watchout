import math

import pytest

from car.object_memory import (
    MAX_GOAL_DISTANCE_M,
    OdomPose,
    RememberedObject,
    parse_object_goal,
    yaw_from_quaternion,
)


def pose(x=0.0, y=0.0, yaw_deg=0.0, stamp=0.0):
    return OdomPose(x_m=x, y_m=y, yaw_rad=math.radians(yaw_deg), stamp=stamp)


def test_object_stays_put_while_car_is_still():
    memory = RememberedObject(1.0, 0.2, pose())

    seen = memory.sighting(pose(stamp=1.0), now=1.0)

    assert seen.x_m == pytest.approx(1.0)
    assert seen.y_m == pytest.approx(0.2)
    assert seen.stamp == 1.0


def test_driving_forward_brings_object_closer():
    memory = RememberedObject(1.0, 0.0, pose())

    seen = memory.sighting(pose(x=0.4, stamp=2.0), now=2.0)

    assert seen.x_m == pytest.approx(0.6)
    assert seen.y_m == pytest.approx(0.0)


def test_turning_left_moves_object_to_the_right():
    memory = RememberedObject(1.0, 0.0, pose())

    seen = memory.sighting(pose(yaw_deg=90.0, stamp=1.0), now=1.0)

    assert seen.x_m == pytest.approx(0.0, abs=1e-9)
    assert seen.y_m == pytest.approx(-1.0)


def test_object_seen_after_car_already_moved_and_turned():
    # 차가 (1, 1)에서 왼쪽 90°를 보고 있을 때 앞 0.5m에서 찾음 → 바닥 (1, 1.5)
    memory = RememberedObject(0.5, 0.0, pose(x=1.0, y=1.0, yaw_deg=90.0))

    seen = memory.sighting(pose(x=1.0, y=1.0, yaw_deg=0.0, stamp=1.0), now=1.0)

    assert seen.x_m == pytest.approx(0.0, abs=1e-9)
    assert seen.y_m == pytest.approx(0.5)


def test_missing_or_old_odom_means_not_seen():
    memory = RememberedObject(1.0, 0.0, pose())

    assert memory.sighting(None, now=1.0) is None
    assert memory.sighting(pose(stamp=0.0), now=1.0, max_age_s=0.3) is None


def test_yaw_from_quaternion():
    half = math.radians(30.0) / 2
    assert yaw_from_quaternion(0.0, 0.0, math.sin(half), math.cos(half)) == pytest.approx(
        math.radians(30.0)
    )
    assert yaw_from_quaternion(0.0, 0.0, 0.0, 1.0) == pytest.approx(0.0)


def test_parse_object_goal_reads_centimeters():
    assert parse_object_goal({"x_cm": 100, "y_cm": -11.5}) == pytest.approx((1.0, -0.115))


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"x_cm": 100},
        {"x_cm": "100", "y_cm": 0},
        {"x_cm": True, "y_cm": 0},
        {"x_cm": float("nan"), "y_cm": 0},
        {"x_cm": MAX_GOAL_DISTANCE_M * 100 + 1, "y_cm": 0},
    ],
)
def test_parse_object_goal_rejects_bad_values(args):
    assert parse_object_goal(args) is None


def test_huge_goal_numbers_are_ignored_without_exception():
    """실수 범위 밖 정수는 float()가 OverflowError를 냈다 (#262)."""
    huge = 10**400
    assert parse_object_goal({"x_cm": huge, "y_cm": 0}) is None
    assert parse_object_goal({"x_cm": 50, "y_cm": -huge}) is None
