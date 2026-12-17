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
- 조이스틱 조종(drive, #205)은 "이 속도로 DRIVE_HOLD_S초만"이다. 폰이 손가락이 닿아 있는 동안
  그보다 자주 다시 보내서 이어 가고, 손을 떼면 stop을 보낸다.
  메시지가 끊기면 DRIVE_HOLD_S 안에 스스로 선다.
  앞으로 갈 때는 다른 명령과 똑같이 장애물 판단을 거치고, 뒤·옆은 더 느리게만 허용한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from demo.protocol import DRIVE_CMD, Command, finite_float

# 2026-11-30 최소리(#80 실차 시험): 0.03m/s도 바퀴가 돈다 (전에 안 돈 건 전원선 접촉 불량).
# 0.15m/s 주행에서 0.66m부터 감속, 39.5cm에서 멈췄다.
DEFAULT_LINEAR_SPEED_MPS = 0.2
# 앞뒤 속도 상한. 이보다 빠르면 멈춤 거리(40cm) 안에서 못 설 수 있다.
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
# 조이스틱 조종 (#205). 폰은 이보다 자주(0.15초마다) 다시 보낸다. 끊기면 이 시간 안에 선다
DRIVE_HOLD_S = 0.5
# 보호자 조이스틱(source guardian)은 인터넷(Firebase)을 거쳐 0.2초 간격이 0.5~1초로 벌어진다.
# 0.5초면 값 사이마다 서 버려 바퀴가 웅 소리만 내고 거의 안 간다 (2026-12-10 실물)
GUARDIAN_DRIVE_HOLD_S = 1.0
# 조이스틱 속도 상한: 앞은 위 MAX_LINEAR_SPEED_MPS, 뒤·옆은 카메라가 못 봐서 느리게
MAX_DRIVE_BACK_MPS = 0.15
MAX_DRIVE_TURN_RAD_S = 1.0
# 이보다 작은 값은 0으로 본다 (손가락 떨림)
DRIVE_DEADBAND = 0.01
DRIVE_LABEL = "🎮 조종 중"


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
    distance_m: float = 0.0
    """앞으로 가기(move)에서 갈 거리. 0이 아니면 car/car_driver.py가 시간이 아니라 보낸 속도로 쌓은
    거리로 멈춘다 (장애물 감속으로 느려져도 서지 않고 끝까지, 2026-12-16)."""
    continuous: bool = False
    """조이스틱 조종(drive, #205)인가. 다음 drive가 오면 처음부터 다시 시작하지 않고 이어 간다
    (장애물 판단 기억을 지우지 않는다, car/car_driver.py의 CarDriver.renew)."""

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
    if cmd.cmd == DRIVE_CMD:
        hold = GUARDIAN_DRIVE_HOLD_S if cmd.source == "guardian" else DRIVE_HOLD_S
        return plan_drive(cmd.args, hold)
    return None


def _number(value: object) -> float | None:
    # bool({"dist_cm": true})·실수 범위 밖 정수(#262)는 finite_float가 막는다
    number = finite_float(value)
    return None if number is None or number == 0 else number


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
    # 장애물 감속이 있는 앞으로 가기만 거리로 끝낸다 (뒤·장애물 판단 없는 이동은 늘 제 속도)
    distance = cm / 100.0 if kind is MotionKind.FORWARD and obstacle_check else 0.0
    return Motion(
        kind,
        sign * speed,
        0.0,
        duration,
        label,
        obstacle_check=obstacle_check,
        distance_m=distance,
    )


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


def _speed(value: object, low: float, high: float) -> float | None:
    """조이스틱 속도 하나: 숫자가 아니면 None, 범위 밖은 자르고, 아주 작으면 0."""
    if value is None:
        return 0.0  # 안 보낸 축은 0
    number = finite_float(value)
    if number is None:
        return None
    v = min(max(number, low), high)
    return 0.0 if abs(v) < DRIVE_DEADBAND else v


def plan_drive(args: dict, hold_s: float = DRIVE_HOLD_S) -> Motion | None:
    """조이스틱 조종 (#205): {"vx": 앞 + m/s, "vy": 왼쪽 + m/s, "wz": 왼쪽 + rad/s}.

    - 앞은 MAX_LINEAR_SPEED_MPS, 뒤·옆은 MAX_DRIVE_BACK_MPS, 회전은 MAX_DRIVE_TURN_RAD_S까지 자른다.
    - 셋 다 0이면 멈춤(STOP).
    - 앞으로 가는 값이 있으면 FORWARD라서 장애물 판단(#80)을 거친다.
      옆·회전을 같이 줘도 앞이 막히면 선다.
    - 숫자가 아닌 값이 있으면 None (모르는 명령처럼 무시).
    """
    vx = _speed(args.get("vx"), -MAX_DRIVE_BACK_MPS, MAX_LINEAR_SPEED_MPS)
    vy = _speed(args.get("vy"), -MAX_DRIVE_BACK_MPS, MAX_DRIVE_BACK_MPS)
    wz = _speed(args.get("wz"), -MAX_DRIVE_TURN_RAD_S, MAX_DRIVE_TURN_RAD_S)
    if vx is None or vy is None or wz is None:
        return None
    if vx == 0.0 and vy == 0.0 and wz == 0.0:
        return STOP
    if vx > 0:
        kind = MotionKind.FORWARD
    elif vx < 0:
        kind = MotionKind.BACKWARD
    elif vy != 0.0:
        kind = MotionKind.STRAFE
    else:
        kind = MotionKind.TURN  # angle_rad 0: 각도가 아니라 시간(DRIVE_HOLD_S)으로 끝난다
    return Motion(kind, vx, wz, hold_s, DRIVE_LABEL, linear_y=vy, continuous=True)


def unsupported_message(cmd: Command) -> str:
    """차가 아직 못 하는 명령일 때 폰에 보여줄 말."""
    if cmd.cmd == "grab":
        return "로봇팔은 아직 연결되지 않았어요 (#48)"
    if cmd.cmd == "go_home":
        return "집 마커를 찾는 기능이 꺼져 있어 집으로 못 가요 (OpenCV aruco 확인)"
    return f"못 하는 명령이에요 ({cmd.cmd})"
