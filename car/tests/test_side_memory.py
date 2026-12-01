"""side_memory 테스트. 옆 장애물이 가까워지다 시야 밖으로 사라지는 상황을 만든다."""

import pytest

from car.obstacle_sensor import ObstacleReading
from car.side_memory import SideMemory, SideMemoryConfig
from car.sidestep import Side


def reading(left=None, right=None):
    return ObstacleReading(stamp=0.0, left_m=left, center_m=None, right_m=right, unknown_ratio=0.9)


def test_nothing_beside_at_start():
    memory = SideMemory()

    assert memory.blocked_sides(0.0) == frozenset()


def test_near_obstacle_that_leaves_view_is_beside_until_passed():
    memory = SideMemory()
    memory.observe(reading(right=0.45), traveled_m=0.0)
    memory.observe(reading(right=0.37), traveled_m=0.08)

    memory.observe(reading(right=None), traveled_m=0.12)  # 시야 밖으로

    # 처음 0.45m에서 본 장애물 + 차 길이 여유 0.30m → 0.75m까지
    assert memory.is_beside(Side.RIGHT, 0.12)
    assert memory.is_beside(Side.RIGHT, 0.70)
    assert not memory.is_beside(Side.RIGHT, 0.76)
    assert not memory.is_beside(Side.LEFT, 0.12)


def test_far_side_obstacle_is_not_remembered():
    memory = SideMemory()
    memory.observe(reading(left=1.2), traveled_m=0.0)

    memory.observe(reading(left=None), traveled_m=0.1)

    assert memory.blocked_sides(0.1) == frozenset()


def test_obstacle_still_in_view_is_not_beside():
    memory = SideMemory()

    memory.observe(reading(left=0.3), traveled_m=0.0)

    assert not memory.is_beside(Side.LEFT, 0.0)


def test_obstacle_replaced_by_far_background_counts_as_left_view():
    memory = SideMemory()
    memory.observe(reading(right=0.4), traveled_m=0.0)

    memory.observe(reading(right=1.8), traveled_m=0.05)  # 그 뒤 먼 벽이 보임

    assert memory.blocked_sides(0.05) == frozenset({Side.RIGHT})


def test_reset_forgets_everything():
    memory = SideMemory()
    memory.observe(reading(left=0.4, right=0.4), traveled_m=0.0)
    memory.observe(reading(), traveled_m=0.1)

    memory.reset()

    assert memory.blocked_sides(0.1) == frozenset()


@pytest.mark.parametrize("kwargs", [{"near_m": 0.0}, {"pass_margin_m": -0.1}])
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        SideMemoryConfig(**kwargs)
