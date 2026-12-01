"""overhead_memory 테스트. 차를 가짜로 움직이며 머리 위 장애물을 기억·망각하는지 본다."""

import math

import pytest

from car.obstacle_sensor import OverheadSighting
from car.overhead_memory import (
    DeadReckoning,
    OverheadMemory,
    OverheadMemoryConfig,
    Pose,
)

START = Pose()
# 1m 앞, 좌우 ±0.3m, 0.5m보다 가까우면 시야 위로 사라지는 선반
SHELF = OverheadSighting(distance_m=1.0, left_m=0.3, right_m=-0.3, visible_beyond_m=0.5)


def remembered(sighting=SHELF) -> OverheadMemory:
    memory = OverheadMemory()
    memory.observe(sighting, START)
    return memory


def test_pose_round_trip():
    pose = Pose(x=0.4, y=-0.2, theta=math.radians(30))

    wx, wy = pose.to_world(1.0, 0.5)

    assert pose.to_car(wx, wy) == pytest.approx((1.0, 0.5))


def test_dead_reckoning_straight_side_and_turn():
    odom = DeadReckoning()

    odom.advance(0.2, 0.0, 0.0, 2.0)  # 앞으로 0.4m
    odom.advance(0.0, 0.1, 0.0, 1.0)  # 왼쪽으로 0.1m
    odom.advance(0.0, 0.0, math.pi / 2, 1.0)  # 왼쪽으로 90도

    assert odom.pose.x == pytest.approx(0.4)
    assert odom.pose.y == pytest.approx(0.1)
    assert odom.pose.theta == pytest.approx(math.pi / 2)
    assert odom.traveled_m == pytest.approx(0.4)


def test_distance_shrinks_as_car_drives_forward():
    memory = remembered()

    assert memory.distance_ahead(START) == pytest.approx(1.0)
    assert memory.distance_ahead(Pose(x=0.6)) == pytest.approx(0.4)


def test_kept_after_it_leaves_view_up_close():
    memory = remembered()
    close = Pose(x=0.7)  # 0.3m 앞: 시야 위로 사라짐

    memory.observe(None, close)

    assert memory.distance_ahead(close) == pytest.approx(0.3)


def test_forgotten_when_it_should_be_visible_but_is_not():
    memory = remembered()

    memory.observe(None, Pose(x=0.2))  # 0.8m 앞: 보여야 하는데 안 보임

    assert not memory.remembering


def test_forgotten_after_driving_past():
    memory = remembered()

    assert memory.distance_ahead(Pose(x=1.2)) == 0.0  # 차 바로 위
    assert memory.distance_ahead(Pose(x=1.4)) is None  # 뒤로 0.4m
    assert not memory.remembering


def test_not_ahead_after_sidestepping_clear():
    # 폭 0.2m짜리 장애물을 왼쪽으로 0.45m 비킴: 길(±0.2m)에서 벗어남
    memory = remembered(
        OverheadSighting(distance_m=0.5, left_m=0.1, right_m=-0.1, visible_beyond_m=0.5)
    )

    assert memory.distance_ahead(Pose(y=0.45)) is None
    assert memory.remembering  # 다시 돌면 길에 들어올 수 있어 기억은 남긴다


def test_still_ahead_when_sidestep_is_not_enough():
    memory = remembered()  # 좌우 ±0.3m

    assert memory.distance_ahead(Pose(y=0.2)) == pytest.approx(1.0)


def test_turning_toward_remembered_obstacle_brings_it_back():
    memory = remembered(
        OverheadSighting(distance_m=0.5, left_m=0.1, right_m=-0.1, visible_beyond_m=0.5)
    )
    beside = Pose(y=0.45)

    assert memory.distance_ahead(beside) is None
    turned = Pose(y=0.45, theta=math.radians(-45))  # 오른쪽으로 45도

    assert memory.distance_ahead(turned) is not None


def test_forgotten_when_far_away():
    memory = remembered()

    assert memory.distance_ahead(Pose(x=-1.5)) is None
    assert not memory.remembering


def test_new_sighting_replaces_old():
    memory = remembered()

    memory.observe(
        OverheadSighting(distance_m=0.6, left_m=0.3, right_m=-0.3, visible_beyond_m=0.5), START
    )

    assert memory.distance_ahead(START) == pytest.approx(0.6)


@pytest.mark.parametrize(
    "kwargs",
    [{"path_half_width_m": 0.0}, {"forget_distance_m": 0.0}, {"pass_margin_m": -0.1}],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        OverheadMemoryConfig(**kwargs)
