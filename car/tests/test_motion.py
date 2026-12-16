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
    assert m.distance_m == pytest.approx(0.3)  # 시간이 아니라 간 거리로 끝낸다 (2026-12-16)


def test_move_forward_capped():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": 1000}'), LIM)
    assert m.duration_s == pytest.approx(MAX_FORWARD_CM / 100 / 0.2)


def test_move_backward_no_obstacle_check_and_short():
    m = plan_motion(cmd('{"cmd": "move", "dist_cm": -100}'), LIM)
    assert m.kind is MotionKind.BACKWARD
    assert m.linear_x < 0
    assert not m.uses_obstacle_check
    assert m.duration_s == pytest.approx(MAX_BACKWARD_CM / 100 / 0.2)
    assert m.distance_m == 0.0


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
    assert short.distance_m == 0.0  # 장애물 판단 없이 가면 늘 제 속도라 시간으로 끝낸다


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


# ── 조이스틱 조종 (drive, #205) ──


def _drive(**values):
    from demo.protocol import drive

    return plan_motion(parse_command(drive(**{"vx": 0, "vy": 0, "wz": 0, **values})))


def test_drive_forward_is_short_and_checks_obstacles():
    from car.motion import DRIVE_HOLD_S

    m = _drive(vx=0.2)
    assert m.kind is MotionKind.FORWARD
    assert m.linear_x == pytest.approx(0.2)
    assert m.duration_s == pytest.approx(DRIVE_HOLD_S)  # 끊기면 0.5초 안에 선다
    assert m.continuous
    assert m.uses_obstacle_check  # 앞으로는 장애물 판단을 거친다


def test_guardian_drive_holds_longer_but_still_checks_obstacles():
    # 보호자 조이스틱은 인터넷을 거쳐 값 사이가 벌어진다: 1초 유지 (그래도 끊기면 1초 안에 선다)
    from car.motion import DRIVE_HOLD_S, GUARDIAN_DRIVE_HOLD_S

    m = _drive(vx=0.2, source="guardian")
    assert GUARDIAN_DRIVE_HOLD_S == pytest.approx(1.0)
    assert m.duration_s == pytest.approx(GUARDIAN_DRIVE_HOLD_S)
    assert m.uses_obstacle_check
    assert _drive(vx=0.2, source="button").duration_s == pytest.approx(DRIVE_HOLD_S)


def test_drive_speeds_are_clipped():
    from car.motion import MAX_DRIVE_BACK_MPS, MAX_DRIVE_TURN_RAD_S, MAX_LINEAR_SPEED_MPS

    assert _drive(vx=5).linear_x == pytest.approx(MAX_LINEAR_SPEED_MPS)
    back = _drive(vx=-5)
    assert back.kind is MotionKind.BACKWARD
    assert back.linear_x == pytest.approx(-MAX_DRIVE_BACK_MPS)  # 뒤는 카메라가 없어 느리게
    side = _drive(vy=-1)
    assert side.kind is MotionKind.STRAFE
    assert side.linear_y == pytest.approx(-MAX_DRIVE_BACK_MPS)
    assert not side.uses_obstacle_check
    assert _drive(wz=9).angular_z == pytest.approx(MAX_DRIVE_TURN_RAD_S)


def test_drive_turn_only_ends_by_time_not_angle():
    m = _drive(wz=-0.5)
    assert m.kind is MotionKind.TURN
    assert m.angle_rad == 0.0  # 각도로 멈추는 회전이 아니다


def test_drive_forward_with_side_and_turn_still_checks_obstacles():
    m = _drive(vx=0.1, vy=0.1, wz=0.3)
    assert m.kind is MotionKind.FORWARD
    assert m.linear_y == pytest.approx(0.1)
    assert m.uses_obstacle_check


def test_drive_all_zero_or_tiny_is_stop():
    assert _drive().kind is MotionKind.STOP
    assert _drive(vx=0.001, wz=-0.005).kind is MotionKind.STOP


def test_drive_bad_values_are_ignored():
    for bad in ('"fast"', "true", "null"):
        cmd = parse_command(f'{{"cmd":"drive","vx":{bad},"vy":0,"wz":0}}')
        if bad == "null":
            assert plan_motion(cmd).kind is MotionKind.STOP  # 빈 값은 0
        else:
            assert plan_motion(cmd) is None
    # 빠진 축은 0
    assert plan_motion(parse_command('{"cmd":"drive","vx":0.1}')).kind is MotionKind.FORWARD


# 실수 범위 밖 정수: JSON 정수는 자릿수 제한이 없어 float()가 OverflowError를 냈다 (#262)
HUGE = "1" + "0" * 400


@pytest.mark.parametrize(
    "text",
    [
        '{"cmd":"drive","vx":' + HUGE + "}",
        '{"cmd":"drive","vx":0.1,"wz":-' + HUGE + "}",
        '{"cmd":"move","dist_cm":' + HUGE + "}",
        '{"cmd":"turn","angle_deg":' + HUGE + "}",
        '{"cmd":"strafe","dist_cm":' + HUGE + "}",
    ],
)
def test_huge_numbers_are_ignored_without_exception(text):
    assert plan_motion(cmd(text), LIM) is None
