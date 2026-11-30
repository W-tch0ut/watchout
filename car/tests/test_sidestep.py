"""sidestep 테스트. 가짜 왼쪽·가운데·오른쪽 거리로 옆걸음 판단을 확인한다."""

import pytest

from car.obstacle_sensor import ObstacleReading
from car.sidestep import Side, Sidestep, SidestepConfig, choose_side

NOW = 10.0
CLEAR_M = 0.5


def reading(left=None, center=None, right=None, stamp=NOW):
    return ObstacleReading(
        stamp=stamp, left_m=left, center_m=center, right_m=right, unknown_ratio=0.9
    )


@pytest.mark.parametrize(
    ("left", "right", "prefer", "expected"),
    [
        (None, None, Side.RIGHT, Side.RIGHT),  # 둘 다 비면 사람 쪽
        (None, None, Side.LEFT, Side.LEFT),
        (0.3, None, Side.LEFT, Side.RIGHT),  # 왼쪽이 막힘
        (None, 0.3, Side.RIGHT, Side.LEFT),
        (1.5, 0.8, Side.RIGHT, Side.LEFT),  # 둘 다 열렸으면 더 넓은 쪽
        (0.8, 0.8, Side.RIGHT, Side.RIGHT),
        (0.3, 0.4, Side.LEFT, None),  # 둘 다 막힘
    ],
)
def test_choose_side(left, right, prefer, expected):
    assert choose_side(reading(left=left, right=right), prefer, CLEAR_M) is expected


def test_moves_left_with_positive_side_speed():
    step = Sidestep()

    assert step.begin(reading(center=0.4, right=0.3), Side.RIGHT, NOW)
    speed = step.update(reading(center=0.4, right=0.3), NOW)

    assert speed == pytest.approx(0.10)  # 오른쪽이 막혀서 왼쪽(+)
    assert step.side is Side.LEFT


def test_moves_right_with_negative_side_speed():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.RIGHT, NOW)

    assert step.update(reading(center=0.4), NOW) == pytest.approx(-0.10)


def test_keeps_going_a_bit_after_path_clears_then_finishes():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)

    step.update(reading(center=0.4), NOW + 1.0)  # 10cm 감
    clearing = step.update(reading(center=None), NOW + 1.5)  # 15cm에서 앞이 뚫림
    still = step.update(reading(center=None), NOW + 2.4)  # 뚫린 뒤 9cm
    done = step.update(reading(center=None), NOW + 2.5)  # 뚫린 뒤 10cm

    assert clearing == pytest.approx(0.10)
    assert still == pytest.approx(0.10)
    assert done is None
    assert not step.active
    assert not step.blocked


def test_far_obstacle_ahead_does_not_count_as_blocked():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)

    step.update(reading(center=1.2), NOW + 0.5)  # 앞 장애물 너머 먼 벽

    assert step.update(reading(center=1.2), NOW + 1.5) is None
    assert not step.blocked


def test_gives_up_after_max_shift():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)

    assert step.update(reading(center=0.4), NOW + 2.9) is not None
    assert step.update(reading(center=0.4), NOW + 3.0) is None  # 30cm
    assert step.blocked


def test_total_shift_never_exceeds_max_even_while_clearing():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)
    step.update(reading(center=0.4), NOW + 2.5)  # 25cm까지 막힘

    step.update(reading(center=None), NOW + 2.6)

    assert step.update(reading(center=None), NOW + 3.0) is None
    assert not step.blocked


def test_gives_up_when_moving_side_gets_blocked():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)

    assert step.update(reading(left=0.45, center=0.4), NOW + 0.5) is None
    assert step.blocked


def test_does_not_start_when_both_sides_blocked():
    step = Sidestep()

    assert not step.begin(reading(left=0.3, center=0.4, right=0.3), Side.LEFT, NOW)
    assert step.blocked
    assert step.update(reading(), NOW) is None


def test_cancel_stops_movement():
    step = Sidestep()
    step.begin(reading(center=0.4), Side.LEFT, NOW)

    step.cancel()

    assert step.update(reading(center=0.4), NOW) is None
    assert not step.active


@pytest.mark.parametrize(
    "kwargs",
    [
        {"side_speed_mps": 0.0},
        {"side_speed_mps": 0.2},
        {"extra_shift_m": 0.3, "max_shift_m": 0.3},
        {"blocked_distance_m": 0.0},
        {"side_clear_m": -1.0},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        SidestepConfig(**kwargs)
