"""움직임 계획 → 0.1초마다 낼 바퀴 속도 (#82).

모터에는 접근하지 않는다. car/motion.py의 Motion을 받아, 지금 시각과 장애물 거리를 보고
"지금 낼 속도(linear_x, linear_y, angular_z)"만 돌려준다.
ROS 노드는 이 값을 그대로 /controller/cmd_vel로 보낸다.

판단 순서 (위에서부터)
1. 멈춤(stop) → 바로 0. 진행 중이던 움직임은 버린다. (멈춤 명령이 가장 먼저)
2. 움직임이 없다 → 0
3. 정해진 시간이 지났다 → 0, 끝남(TIME_UP)
4. 앞으로 가는 중이면 장애물 판단(#80 StopPolicy)의 속도 배율을 곱한다.
   장애물·사각지대 때문에 HOLD_S 넘게 서 있으면 끝남(BLOCKED). '이리 와'에서는 "사용자 앞 도착"이다.

장애물 판단은 SpeedGate 자리에 끼운다. 실제 차에서는 car/stop_policy.py의 StopPolicy(최소리, #80),
테스트에서는 가짜 판단을 끼운다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from car.motion import Motion, MotionKind
from car.obstacle_sensor import ObstacleReading

# 장애물 앞에서 이만큼 계속 서 있으면 움직임을 끝낸다.
HOLD_S = 1.0
# StopPolicy가 "앞에 무언가 있어서" 멈췄을 때의 이유. (no_data는 카메라 문제라 도착으로 보지 않는다)
BLOCKING_REASONS = ("obstacle", "blind_spot")


class SpeedDecisionLike(Protocol):
    ratio: float
    reason: object


class SpeedGate(Protocol):
    """장애물 판단을 끼우는 자리. car/stop_policy.py의 StopPolicy가 이 모양이다."""

    def decide(self, reading: ObstacleReading | None, now: float) -> SpeedDecisionLike: ...

    def reset(self) -> None: ...


class Finish(Enum):
    TIME_UP = "time_up"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Tick:
    linear_x: float
    angular_z: float
    reason: str
    """로그에 남길 이유 (idle, turn, clear, slow, obstacle, no_data …)"""
    finished: Finish | None = None
    """이번 tick에서 움직임이 끝났으면 그 이유."""
    motion: Motion | None = None
    """끝난 움직임 (finished가 있을 때)."""
    linear_y: float = 0.0
    """옆 속도 (왼쪽 +, strafe일 때만)."""

    @property
    def is_stop(self) -> bool:
        return self.linear_x == 0.0 and self.linear_y == 0.0 and self.angular_z == 0.0


IDLE = Tick(0.0, 0.0, "idle")


def _reason_text(reason: object) -> str:
    value = getattr(reason, "value", reason)
    return str(value)


class CarDriver:
    """한 번에 하나의 움직임만 한다. 새 명령이 오면 이전 움직임을 버린다.

    스레드 안전하지 않다. 노드에서 lock으로 감싸서 쓴다.
    """

    def __init__(self, gate: SpeedGate, hold_s: float = HOLD_S) -> None:
        self._gate = gate
        self._hold_s = hold_s
        self._motion: Motion | None = None
        self._started_at = 0.0
        self._blocked_since: float | None = None

    @property
    def active(self) -> Motion | None:
        return self._motion

    def start(self, motion: Motion, now: float) -> None:
        if motion.kind is MotionKind.STOP:
            self.stop()
            return
        self._gate.reset()  # 사각지대 기억은 움직임마다 새로 시작한다
        self._motion = motion
        self._started_at = now
        self._blocked_since = None

    def stop(self) -> Motion | None:
        """멈춤. 진행 중이던 움직임을 돌려준다 (없으면 None)."""
        previous, self._motion = self._motion, None
        self._blocked_since = None
        return previous

    def tick(self, reading: ObstacleReading | None, now: float) -> Tick:
        motion = self._motion
        if motion is None:
            return IDLE
        if now - self._started_at >= motion.duration_s:
            self.stop()
            return Tick(0.0, 0.0, Finish.TIME_UP.value, Finish.TIME_UP, motion)
        if not motion.uses_obstacle_check:
            return Tick(
                motion.linear_x, motion.angular_z, motion.kind.value, linear_y=motion.linear_y
            )

        decision = self._gate.decide(reading, now)
        reason = _reason_text(decision.reason)
        ratio = min(max(float(decision.ratio), 0.0), 1.0)
        if ratio == 0.0 and reason in BLOCKING_REASONS:
            if self._blocked_since is None:
                self._blocked_since = now
            elif now - self._blocked_since >= self._hold_s:
                self.stop()
                return Tick(0.0, 0.0, reason, Finish.BLOCKED, motion)
        else:
            self._blocked_since = None
        return Tick(motion.linear_x * ratio, motion.angular_z, reason)
