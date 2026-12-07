"""명령 → 움직임 계획 테스트 (#82). 차 없이 돈다."""

import math

import pytest

from car.motion import (
    MAX_BACKWARD_CM,
    MAX_FORWARD_CM,
    MAX_STRAFE_CM,
    MAX_STRAFE_SPEED_MPS,
    MAX_TURN_DEG,
    PRECISE_SPEED_MPS,
    MotionKind,
    MotionLimits,
    plan_motion,
    unsupported_message,
)
from demo.protocol import parse_command

LIM = MotionLimits(linear_speed_mps=0.2, turn_speed_rad_s=1.0, approach_s=5.0)


def cmd(text: str):
    command = parse_command(text)
    assert command is not None
    return command


def test_stop_is_zero_speed():
    m = plan_motion(cmd('{"cmd": "stop"}'), LIM)
    assert m.kind is MotionKind.STOP
    assert m.linear_x == 0 and m.angular_z == 0


def test_approach_goes_forward_slowly_with_obstacle_check_and_time_limit():
    m = plan_motion(cmd('{"cmd": "approach", "target": "user", "source": "gesture"}'), LIM)
    assert m.kind is MotionKind.FORWARD
    assert m.linear_x == pytest.approx(0.2)
    assert m.duration_s == pytest.approx(5.0)
    assert m.uses_obstacle_check


def test_follow_same_motion_as_approach():
    m = plan_motion(cmd('{"cmd": "follow", "target": "user"}'), LIM)
    assert m.kind is MotionKind.FORWARD
    assert "따라" in m.label


def test_move_forward_time_from_distance():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": 30}'), LIM)
    assert m.kind is MotionKind.FORWARD
    assert m.duration_s == pytest.approx(0.3 / 0.2)


def test_move_forward_capped():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": 1000}'), LIM)
    assert m.duration_s == pytest.approx(MAX_FORWARD_CM / 100 / 0.2)


def test_move_backward_no_obstacle_check_and_short():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": -100}'), LIM)
    assert m.kind is MotionKind.BACKWARD
    assert m.linear_x < 0
    assert not m.uses_obstacle_check
    assert m.duration_s == pytest.approx(MAX_BACKWARD_CM / 100 / 0.2)


def test_turn_left_positive_right_negative():
    left = plan_motion(cmd('{"cmd": "turn", "angle_deg": 90}'), LIM)
    right = plan_motion(cmd('{"cmd": "turn", "angle_deg": -90}'), LIM)
    assert left.angular_z > 0 and right.angular_z < 0
    assert left.duration_s == pytest.approx(math.pi / 2)
    assert "왼쪽" in left.label and "오른쪽" in right.label
    # 각도도 넘겨서 차가 자이로로 실제 돈 각도를 맞춘다 (car_driver)
    assert left.angle_rad == pytest.approx(math.pi / 2)
    assert right.angle_rad == pytest.approx(-math.pi / 2)


def test_turn_capped():
    m = plan_motion(cmd('{"cmd": "turn", "angle_deg": 720}'), LIM)
    assert m.duration_s == pytest.approx(math.radians(MAX_TURN_DEG))
    assert m.angle_rad == pytest.approx(math.radians(MAX_TURN_DEG))


@pytest.mark.parametrize(
    "text",
    [
        '{"cmd": "move"}',
        '{"cmd": "move", "dist_cm": "30"}',
        '{"cmd": "move", "dist_cm": true}',
        '{"cmd": "move", "dist_cm": 0}',
        '{"cmd": "turn", "angle_deg": NaN}',
        '{"cmd": "grab", "target": "phone"}',
        '{"cmd": "go_home"}',
        '{"cmd": "dance"}',
    ],
)
def test_bad_or_unsupported_gives_no_motion(text):
    assert plan_motion(cmd(text), LIM) is None


def test_unsupported_messages():
    assert "로봇팔" in unsupported_message(cmd('{"cmd": "grab", "target": "phone"}'))
    assert "dance" in unsupported_message(cmd('{"cmd": "dance"}'))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"linear_speed_mps": 0.5},
        {"linear_speed_mps": 0},
        {"turn_speed_rad_s": 3},
        {"approach_s": 0},
    ],
)
def test_limits_reject_unsafe_values(kwargs):
    with pytest.raises(ValueError):
        MotionLimits(**kwargs)


def test_short_move_goes_slowly():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": 6}'), LIM)
    assert m.linear_x == pytest.approx(PRECISE_SPEED_MPS)
    assert m.duration_s == pytest.approx(0.06 / PRECISE_SPEED_MPS)
    assert m.uses_obstacle_check


def test_ten_cm_is_still_precise_but_longer_is_normal_speed():
    assert plan_motion(cmd('{"cmd": "move", "dist_cm": 10}'), LIM).linear_x == pytest.approx(
        PRECISE_SPEED_MPS
    )
    assert plan_motion(cmd('{"cmd": "move", "dist_cm": 11}'), LIM).linear_x == pytest.approx(0.2)


def test_skip_obstacle_check_only_for_short_moves():
    short = plan_motion(cmd('{"cmd": "move", "dist_cm": 8}'), LIM, skip_obstacle_check=True)
    long = plan_motion(cmd('{"cmd": "move", "dist_cm": 30}'), LIM, skip_obstacle_check=True)
    assert not short.uses_obstacle_check
    assert long.uses_obstacle_check  # 길게 갈 때는 팔 부탁이어도 장애물을 본다


def test_strafe_left_positive_right_negative():
    left = plan_motion(cmd('{"cmd": "strafe", "dist_cm": 3}'), LIM)
    right = plan_motion(cmd('{"cmd": "strafe", "dist_cm": -12}'), LIM)
    assert left.kind is MotionKind.STRAFE
    assert left.linear_y == pytest.approx(PRECISE_SPEED_MPS)  # 3cm: 천천히
    assert left.linear_x == 0.0 and left.angular_z == 0.0
    assert right.linear_y == pytest.approx(-MAX_STRAFE_SPEED_MPS)  # 12cm: 옆걸음 상한 속도
    assert "왼쪽" in left.label and "오른쪽" in right.label
    assert not left.uses_obstacle_check  # 옆은 카메라가 못 본다


def test_strafe_capped():
    m = plan_motion(cmd('{"cmd": "strafe", "dist_cm": 100}'), LIM)
    assert m.duration_s == pytest.approx(MAX_STRAFE_CM / 100 / MAX_STRAFE_SPEED_MPS)


@pytest.mark.parametrize(
    "text",
    ['{"cmd": "strafe"}', '{"cmd": "strafe", "dist_cm": 0}', '{"cmd": "strafe", "dist_cm": "3"}'],
)
def test_bad_strafe_gives_no_motion(text):
    assert plan_motion(cmd(text), LIM) is None
