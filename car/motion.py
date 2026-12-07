"""폰·워치 명령 → 바퀴 움직임 계획 (#82).

모터에는 접근하지 않는다. 명령(demo/protocol.py의 Command)을 받아
"어느 방향으로, 얼마나 빠르게, 몇 초 동안" 움직일지만 정한다. 그래서 차 없이 테스트할 수 있다.
실제 바퀴 명령은 car/car_driver.py가 이 계획을 0.1초마다 속도로 바꾸고,
car/watchout_car_node.py가 ROS2 /controller/cmd_vel로 보낸다.

안전 원칙
- 모든 움직임에는 끝나는 시간이 있다. 폰과 통신이 끊겨도 길어야 몇 초 뒤에는 스스로 선다.
- 앞으로 가는 움직임만 장애물 판단(#80 StopPolicy)을 거친다. 뒤쪽·옆에는 카메라가 없어서
  뒤로 가기·옆걸음(strafe)은 짧은 거리만 허용한다.
- 10cm 이하의 짧은 이동은 0.05m/s로 천천히 간다. 0.1초마다 2cm씩 가면 맞추기 어렵다 (#122).
- 팔이 물건을 잡는 동안(3단계) 팔이 부탁한 짧은 앞 이동은 장애물 판단을 하지 않는다.
  집을 물건 자체가 장애물로 잡혀 0.40m 앞에서 멈추기 때문이다 (#122, skip_obstacle_check).
- 로봇팔(grab)은 아직 차가 못 한다 → 계획 없음(None).
- 집으로(go_home)는 한 번의 움직임이 아니라서 여기서 계획하지 않는다(None).
  차 노드가 car/home_return.py로 처리한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from demo.protocol import Command

# 2026-11-30 최소리(#80 실차 시험): 0.03m/s도 바퀴가 돈다 (전에 안 돈 건 전원선 접촉 불량).
# 0.15m/s 주행에서 0.66m부터 감속, 39.5cm에서 멈췄다.
DEFAULT_LINEAR_SPEED_MPS = 0.2
# car/forward_drive.py와 같은 상한. 이보다 빠르면 멈춤 거리(40cm) 안에서 못 설 수 있다.
MAX_LINEAR_SPEED_MPS = 0.3
DEFAULT_TURN_SPEED_RAD_S = 1.0
MAX_TURN_SPEED_RAD_S = 2.0
# '이리 와'로 앞으로 가는 최대 시간. 사용자를 찾는 비전(#43)이 생기기 전까지는 짧게 앞으로만 간다.
DEFAULT_APPROACH_S = 5.0
# 한 번에 갈 수 있는 거리·각도 상한 (잘못된 명령으로 멀리 가 버리지 않게)
MAX_FORWARD_CM = 100.0
MAX_BACKWARD_CM = 30.0  # 뒤에는 카메라가 없다
MAX_TURN_DEG = 180.0
# 옆은 카메라가 못 본다 (#94). 팔이 좌우를 맞추는 용도라 짧게 둔다 (팔 칸 ±10cm).
MAX_STRAFE_CM = 15.0
# 옆걸음 속도 상한 (#94 Sidestep과 같음)
MAX_STRAFE_SPEED_MPS = 0.15
# 이 거리 이하는 "정밀 이동": 천천히 간다 (#122, 성완님 요청)
PRECISE_MAX_CM = 10.0
PRECISE_SPEED_MPS = 0.05


class MotionKind(Enum):
    STOP = "stop"
    FORWARD = "forward"
    BACKWARD = "backward"
    TURN = "turn"
    STRAFE = "strafe"


@dataclass(frozen=True)
class MotionLimits:
    linear_speed_mps: float = DEFAULT_LINEAR_SPEED_MPS
    turn_speed_rad_s: float = DEFAULT_TURN_SPEED_RAD_S
    approach_s: float = DEFAULT_APPROACH_S

    def __post_init__(self) -> None:
        if not 0 < self.linear_speed_mps <= MAX_LINEAR_SPEED_MPS:
            raise ValueError(f"linear_speed_mps must be in (0, {MAX_LINEAR_SPEED_MPS}]")
        if not 0 < self.turn_speed_rad_s <= MAX_TURN_SPEED_RAD_S:
            raise ValueError(f"turn_speed_rad_s must be in (0, {MAX_TURN_SPEED_RAD_S}]")
        if self.approach_s <= 0:
            raise ValueError("approach_s must be positive")


@dataclass(frozen=True)
class Motion:
    """한 번의 움직임. 속도는 ROS Twist와 같은 뜻이다 (linear_x: 앞 +, linear_y: 왼쪽 +,
    angular_z: 왼쪽 +)."""

    kind: MotionKind
    linear_x: float
    angular_z: float
    duration_s: float
    label: str
    """폰 화면에 보여줄 설명."""
    linear_y: float = 0.0
    obstacle_check: bool = True
    """False면 앞으로 가도 장애물 판단을 하지 않는다 (팔이 잡는 동안의 짧은 이동만)."""
    angle_rad: float = 0.0
    """회전(turn)에서 돌 각도 (왼쪽 +). 0이 아니면 car/car_driver.py가 실제로 돈 각도(자이로)로
    멈춘다. duration_s는 보낸 속도로 셈한 예상 시간이다."""

    @property
    def uses_obstacle_check(self) -> bool:
        """앞으로 갈 때만 장애물 판단을 거친다."""
        return self.kind is MotionKind.FORWARD and self.obstacle_check


STOP = Motion(MotionKind.STOP, 0.0, 0.0, 0.0, "멈춥니다")


def plan_motion(
    cmd: Command, limits: MotionLimits | None = None, *, skip_obstacle_check: bool = False
) -> Motion | None:
    """명령 → 움직임. 차가 못 하는 명령이거나 값이 이상하면 None.

    skip_obstacle_check: 팔이 잡는 동안 팔이 부탁한 이동일 때만 True로 준다.
    그래도 정밀 이동(10cm 이하)일 때만 장애물 판단을 뺀다.
    """
    lim = limits or MotionLimits()
    if cmd.cmd == "stop":
        return STOP
    if cmd.cmd in ("approach", "follow"):
        # 지금은 둘 다 "앞으로 천천히, 장애물(사람 포함) 40cm 앞에서 멈춤".
        # 사람을 찾아 방향을 트는 것은 #43(로봇카 담당)에서 붙인다.
        label = "사용자 쪽으로 다가갑니다" if cmd.cmd == "approach" else "사용자를 따라갑니다"
        return Motion(MotionKind.FORWARD, lim.linear_speed_mps, 0.0, lim.approach_s, label)
    if cmd.cmd == "move":
        return _plan_move(cmd.args.get("dist_cm"), lim, skip_obstacle_check)
    if cmd.cmd == "turn":
        return _plan_turn(cmd.args.get("angle_deg"), lim)
    if cmd.cmd == "strafe":
        return _plan_strafe(cmd.args.get("dist_cm"), lim)
    return None


def _number(value: object) -> float | None:
    # bool은 int의 한 종류라서 따로 막는다 ({"dist_cm": true} 같은 잘못된 값)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value) or value == 0:
        return None
    return float(value)


def _speed_for(cm: float, normal_mps: float) -> float:
    """짧은 이동은 천천히 (정밀 이동)."""
    return min(normal_mps, PRECISE_SPEED_MPS) if cm <= PRECISE_MAX_CM else normal_mps


def _plan_move(dist_cm: object, lim: MotionLimits, skip_obstacle_check: bool) -> Motion | None:
    d = _number(dist_cm)
    if d is None:
        return None
    if d > 0:
        cm = min(d, MAX_FORWARD_CM)
        kind, sign, label = MotionKind.FORWARD, 1.0, f"앞으로 {cm:g}cm 갑니다"
    else:
        cm = min(-d, MAX_BACKWARD_CM)
        kind, sign, label = MotionKind.BACKWARD, -1.0, f"뒤로 {cm:g}cm 갑니다"
    speed = _speed_for(cm, lim.linear_speed_mps)
    duration = (cm / 100.0) / speed
    obstacle_check = not (skip_obstacle_check and cm <= PRECISE_MAX_CM)
    return Motion(kind, sign * speed, 0.0, duration, label, obstacle_check=obstacle_check)


def _plan_strafe(dist_cm: object, lim: MotionLimits) -> Motion | None:
    d = _number(dist_cm)
    if d is None:
        return None
    cm = min(abs(d), MAX_STRAFE_CM)
    sign = 1.0 if d > 0 else -1.0  # 왼쪽 +
    speed = _speed_for(cm, min(lim.linear_speed_mps, MAX_STRAFE_SPEED_MPS))
    side = "왼쪽" if sign > 0 else "오른쪽"
    return Motion(
        MotionKind.STRAFE,
        0.0,
        0.0,
        (cm / 100.0) / speed,
        f"{side}으로 {cm:g}cm 옆걸음합니다",
        linear_y=sign * speed,
    )


def _plan_turn(angle_deg: object, lim: MotionLimits) -> Motion | None:
    a = _number(angle_deg)
    if a is None:
        return None
    deg = min(abs(a), MAX_TURN_DEG)
    sign = 1.0 if a > 0 else -1.0  # 왼쪽 +, 오른쪽 - (protocol.py, ROS 모두 같은 방향)
    duration = math.radians(deg) / lim.turn_speed_rad_s
    side = "왼쪽" if sign > 0 else "오른쪽"
    return Motion(
        MotionKind.TURN,
        0.0,
        sign * lim.turn_speed_rad_s,
        duration,
        f"{side}으로 {deg:g}° 돕니다",
        angle_rad=sign * math.radians(deg),
    )


def unsupported_message(cmd: Command) -> str:
    """차가 아직 못 하는 명령일 때 폰에 보여줄 말."""
    if cmd.cmd == "grab":
        return "로봇팔은 아직 연결되지 않았어요 (#48)"
    if cmd.cmd == "go_home":
        return "집 마커를 찾는 기능이 꺼져 있어 집으로 못 가요 (OpenCV aruco 확인)"
    return f"못 하는 명령이에요 ({cmd.cmd})"
