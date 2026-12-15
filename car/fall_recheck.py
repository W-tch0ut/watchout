"""낙상 후보 다시 보기 (#46): 가까이 가서 보고, 그래도 모르면 옆으로 비켜서서 본다.

낙상 흐름(fall_flow)이 둘러봐도 쓰러짐을 확정하지 못했는데, 서 있지 않은 사람을 같은 자리에서
여러 번 봤으면(candidate_deg) 또는 다가가 다시 볼 때 사람이 한 장도 안 보였으면(not_seen) 부른다.
머리가 차 반대쪽(발이 차 쪽)으로 누우면 정면에서는 몸이 짧은 덩어리로 보여 "모름"만 나온다
(2026-12-15 실물: 1.5m 바닥, 가로/세로 1.2, 관절 4/17). 옆에서 보면 몸이 길게 보인다.

1. 그쪽으로 돌고 앞 1m까지 곧장 간다 (차 깊이 카메라 거리, 최대 2.5m).
2. 손목 카메라로 4초 본다 (안 보이면 손목을 숙여 바닥 쪽도 본다, 실행하는 쪽).
3. 모르겠으면 왼쪽·오른쪽 중 비었다고 잰 쪽으로 0.5m 옆걸음한 뒤 몸 가운데 쪽으로 돌아 6초 본다.

확정은 언제나 카메라 자세 판단(누움 3초, FallJudge)으로만 한다. 깊이로 잰 높이만으로는 확정하지
않는다: 낮은 가방·상자도 누운 사람이 된다 (2026-12-15 사용자 결정).

결과
- confirmed: 누움 3초 (moving 포함)
- not_fallen: 사람이 대부분 서 있음·앉음으로 보임
- unchecked: 사람은 봤는데 판단하지 못함 → 폰에 checked:false (보호자에게 "확인 못 한 낙상 의심")
- false_alarm: 가까이서도 옆에서도 사람이 한 장도 안 보임 → 후보가 착각. 원래 결과를 그대로 쓴다
  (2026-12-15 실물: 빈 방 화면 구석을 사람으로 7번 봐서 확인하러 감)

옆걸음: 카메라가 차 바로 옆을 못 본다. 장애물 거리 None은 "비어 있음"이 아니라 "못 찾음"이라,
차 가까운 곳을 대부분 잰 사진(못 잰 비율 20% 이하)에서 못 찾았을 때만 비었다고 본다
(2026-12-15 실물: 못 잰 쪽을 비었다고 보고 옆걸음함). 앞이 0.40m보다 가까우면 먼저 0.15m 물러난다.

순서만 정하고, 실제 일(돌기·가기·보기·옆걸음)은 RecheckPorts로 받는다. 차 없이 가짜로 테스트한다.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

DEFAULT_ARRIVE_M = 1.0
DEFAULT_MAX_DRIVE_M = 2.5
DEFAULT_LOOK_FRONT_S = 4.0
DEFAULT_LOOK_SIDE_S = 6.0
DEFAULT_SIDE_STEP_M = 0.5  # 팔 든 채 옆걸음 한 번 최대 (이리 와 #208과 같음)
DEFAULT_SIDE_MIN_CLEAR_M = 0.8
DEFAULT_MAX_UNKNOWN_RATIO = 0.2
DEFAULT_BACKOFF_IF_AHEAD_M = 0.40
DEFAULT_BACKOFF_M = 0.15
# 발 쪽 앞 거리 + 이만큼에 몸 가운데가 있다고 보고, 옆걸음 뒤 돌 각도를 정한다.
DEFAULT_BODY_BEYOND_M = 0.8
# 이보다 작게 틀어져 있으면 돌지 않는다.
DEFAULT_MIN_TURN_DEG = 3.0
CLEAR_FAR_M = 9.0


class Seen(Enum):
    """한 번 보기의 결과."""

    CONFIRMED = "confirmed"
    UPRIGHT = "upright"
    UNKNOWN = "unknown"
    NONE = "none"
    """사람이 한 장도 안 보임."""


class Outcome(Enum):
    CONFIRMED = "confirmed"
    NOT_FALLEN = "not_fallen"
    UNCHECKED = "unchecked"
    FALSE_ALARM = "false_alarm"


@dataclass(frozen=True)
class Look:
    seen: Seen
    moving: bool | None = None


@dataclass(frozen=True)
class Room:
    """차 깊이 카메라로 잰 앞·옆 (ObstacleReading과 같은 뜻)."""

    front_m: float | None
    left_m: float | None
    right_m: float | None
    unknown_ratio: float


@dataclass(frozen=True)
class RecheckResult:
    outcome: Outcome
    moving: bool | None = None
    detail: str = ""


@dataclass(frozen=True)
class RecheckConfig:
    arrive_m: float = DEFAULT_ARRIVE_M
    max_drive_m: float = DEFAULT_MAX_DRIVE_M
    look_front_s: float = DEFAULT_LOOK_FRONT_S
    look_side_s: float = DEFAULT_LOOK_SIDE_S
    side_step_m: float = DEFAULT_SIDE_STEP_M
    side_min_clear_m: float = DEFAULT_SIDE_MIN_CLEAR_M
    max_unknown_ratio: float = DEFAULT_MAX_UNKNOWN_RATIO
    backoff_if_ahead_m: float = DEFAULT_BACKOFF_IF_AHEAD_M
    backoff_m: float = DEFAULT_BACKOFF_M
    body_beyond_m: float = DEFAULT_BODY_BEYOND_M
    min_turn_deg: float = DEFAULT_MIN_TURN_DEG

    def __post_init__(self) -> None:
        positives = (
            self.arrive_m,
            self.max_drive_m,
            self.look_front_s,
            self.look_side_s,
            self.side_step_m,
            self.side_min_clear_m,
            self.backoff_m,
            self.body_beyond_m,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("distances and times must be positive")
        if not 0 <= self.max_unknown_ratio <= 1:
            raise ValueError("max_unknown_ratio must be in [0, 1]")


@dataclass
class RecheckPorts:
    """다시 보기에 필요한 실제 일. 노드가 채우고, 테스트는 가짜를 넣는다. 실패·멈춤이면 False."""

    turn: Callable[[float], bool]
    """제자리 회전 (왼쪽 +, 도)."""
    drive_to: Callable[[float, float], float | None]
    """앞 arrive_m까지 곧장 (최대 max_m). 멈춘 뒤 앞 거리(m, 못 재면 None). 멈춤이면 None."""
    look: Callable[[float, str], Look]
    """seconds 동안 손목 카메라로 쓰러짐 판단. label은 기록용."""
    room: Callable[[], Room | None]
    back: Callable[[float], bool]
    """천천히 뒤로 (m). 뒤는 카메라가 못 본다."""
    strafe: Callable[[float], bool]
    """옆걸음 (m, 왼쪽 +). 옆은 카메라가 못 본다."""
    cancelled: Callable[[], bool]
    log: Callable[[str], None]


def side_clearance(distance: float | None, unknown_ratio: float, cfg: RecheckConfig) -> float:
    """한쪽 옆이 얼마나 비었다고 믿는지 (m). 못 잰 쪽은 0 (막힘)."""
    if distance is not None:
        return distance
    return CLEAR_FAR_M if unknown_ratio <= cfg.max_unknown_ratio else 0.0


def choose_side(room: Room, cfg: RecheckConfig) -> float | None:
    """옆걸음할 쪽 (왼쪽 +1, 오른쪽 -1). 비었다고 확실히 잰 쪽이 없으면 None."""
    left = side_clearance(room.left_m, room.unknown_ratio, cfg)
    right = side_clearance(room.right_m, room.unknown_ratio, cfg)
    clear, sign = max((left, 1.0), (right, -1.0))
    return sign if clear >= cfg.side_min_clear_m else None


def turn_back_deg(sign: float, ahead_m: float | None, cfg: RecheckConfig) -> float:
    """옆걸음한 뒤 몸 가운데 쪽으로 돌 각도 (왼쪽 +)."""
    body = (ahead_m if ahead_m is not None else cfg.arrive_m) + cfg.body_beyond_m
    return -sign * math.degrees(math.atan2(cfg.side_step_m, body))


def run_fall_recheck(
    bearing_deg: float, ports: RecheckPorts, cfg: RecheckConfig | None = None
) -> RecheckResult:
    """후보 쪽으로 가서 보고, 모르면 옆에서 본다."""
    cfg = cfg or RecheckConfig()
    if abs(bearing_deg) >= cfg.min_turn_deg and not ports.turn(bearing_deg):
        return RecheckResult(Outcome.UNCHECKED, detail="turn failed")
    if ports.cancelled():
        return RecheckResult(Outcome.UNCHECKED, detail="stopped")
    ahead = ports.drive_to(cfg.arrive_m, cfg.max_drive_m)
    if ports.cancelled():
        return RecheckResult(Outcome.UNCHECKED, detail="stopped")

    front = ports.look(cfg.look_front_s, "front")
    if front.seen is Seen.CONFIRMED:
        return RecheckResult(Outcome.CONFIRMED, front.moving, "front")
    if front.seen is Seen.UPRIGHT:
        return RecheckResult(Outcome.NOT_FALLEN, detail="front")
    front_none = front.seen is Seen.NONE
    no_side = RecheckResult(Outcome.FALSE_ALARM if front_none else Outcome.UNCHECKED)
    if ports.cancelled():
        return RecheckResult(Outcome.UNCHECKED, detail="stopped")

    room = ports.room()
    if room is not None and room.front_m is not None and room.front_m < cfg.backoff_if_ahead_m:
        ports.log(f"recheck: front {room.front_m:.2f}m too close → back {cfg.backoff_m}m")
        if not ports.back(cfg.backoff_m):
            return RecheckResult(Outcome.UNCHECKED, detail="stopped")
        room = ports.room()
    if room is None:
        ports.log("recheck: no depth → no sidestep")
        return RecheckResult(no_side.outcome, detail="no depth")
    sign = choose_side(room, cfg)
    ports.log(
        f"recheck: side left {room.left_m} right {room.right_m} "
        f"unknown {room.unknown_ratio:.2f} → {'none' if sign is None else sign}"
    )
    if sign is None:
        return RecheckResult(no_side.outcome, detail="no room to sidestep")
    if not ports.strafe(sign * cfg.side_step_m):
        return RecheckResult(Outcome.UNCHECKED, detail="stopped")
    if not ports.turn(turn_back_deg(sign, ahead, cfg)):
        return RecheckResult(Outcome.UNCHECKED, detail="turn failed")

    side = ports.look(cfg.look_side_s, "side")
    if side.seen is Seen.CONFIRMED:
        return RecheckResult(Outcome.CONFIRMED, side.moving, "side")
    if side.seen is Seen.UPRIGHT:
        return RecheckResult(Outcome.NOT_FALLEN, detail="side")
    if side.seen is Seen.NONE and front_none:
        return RecheckResult(Outcome.FALSE_ALARM, detail="nobody up close")
    return RecheckResult(Outcome.UNCHECKED, detail="side")
