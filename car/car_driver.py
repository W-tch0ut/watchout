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

회전(turn)은 돌 각도(Motion.angle_rad)가 있으면 시간이 아니라 실제로 돈 각도로 멈춘다 (2026-12-07).
보낸 속도 × 시간만 믿으면 왼쪽 30° → 오른쪽 30°를 해도 덜 돌아 한쪽으로 틀어졌다 (바퀴 시험).
- 노드가 tick마다 자이로로 잰 지난 0.1초의 회전 속도(yaw_rate)를 넣어 주면 그걸 쌓는다.
  자이로가 없거나 오래됐으면(None) 그동안은 보낸 속도로 어림한다 (예전과 같음).
- 남은 각도가 TURN_SLOW_RAD 안이면 천천히(최소 TURN_MIN_SPEED_RAD_S, 더 느리면 바퀴가 거의 안 돎),
  TURN_TOLERANCE_RAD 안이면 멈춘다 (끝남 REACHED).
- 바퀴가 미끄러지거나 멈춰도 끝나게 예상 시간 × TURN_TIME_MARGIN + TURN_TIME_EXTRA_S가 지나면
  TIME_UP으로 끝낸다.

앞으로 가기(move)도 갈 거리(Motion.distance_m)가 있으면 시간이 아니라 보낸 속도로 쌓은 거리로 멈춘다
(2026-12-16). 시간만 보면 앞 0.70m 안의 무언가 때문에 30%로 느려질 때 63cm 명령에 12cm만 가고 서서,
가져오기 도구가 남은 거리로 다시 보내기를 되풀이해 멈췄다 갔다 했다. 앞이 막혀 서면(HOLD_S) 그대로
BLOCKED로 끝나고, 바퀴가 미끄러져도 끝나게 예상 시간 × MOVE_TIME_MARGIN + MOVE_TIME_EXTRA_S가
지나면 TIME_UP. /odom도 보낸 속도를 쌓은 값이라 가져오기 도구가 잰 거리와 맞는다.
움직이는 동안 본 가장 가까운 앞 거리를 closest_m로 남긴다 (노드가 끝날 때 기록, 원인 찾기용).

조이스틱 조종(drive, #205)은 0.15초마다 새 움직임이 온다. start()로 받으면 매번 장애물 기억과
"막혀 서 있던 시간"이 지워져서 막혀도 끝남(BLOCKED)이 안 나온다. 그래서 renew()로 이어 받는다.
조이스틱은 막혀도 끝내지 않고(사각지대 기억을 지우지 않게, 돌기·옆은 계속 되게) 막힌 첫 tick부터
Tick.blocked로 알린다. 전에는 HOLD_S(1초) 더 밀어야 "못 가요"가 나와 늦었다 (2026-12-09 실물).

장애물 판단은 SpeedGate 자리에 끼운다. 실제 차에서는 car/stop_policy.py의 StopPolicy(최소리, #80),
테스트에서는 가짜 판단을 끼운다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from car.motion import Motion, MotionKind
from car.obstacle_sensor import ObstacleReading

# 장애물 앞에서 이만큼 계속 서 있으면 움직임을 끝낸다.
HOLD_S = 1.0
# StopPolicy가 "앞에 무언가 있어서" 멈췄을 때의 이유. (no_data는 카메라 문제라 도착으로 보지 않는다)
BLOCKING_REASONS = ("obstacle", "blind_spot")
# 회전: 목표까지 이만큼 남으면 멈춘다 (멈출 때 조금 더 미끄러진다)
TURN_TOLERANCE_RAD = math.radians(2.0)
# 남은 각도가 이보다 작으면 남은 각도에 비례해 줄인다 (rad/s per rad).
# 25°였을 때 끝에서 오래 느리게 돌다 팔 배터리 무게로 바퀴가 덜 돌았다 (2026-12-07).
# 돌 때 나는 웅 소리는 이 값으로도 그대로다(많이 돌수록 커짐). 소리는 고치지 않기로 함 (2026-12-08).
TURN_SLOW_RAD = math.radians(15.0)
TURN_SLOW_GAIN = 2.5
# 이보다 느리면 바퀴가 거의 안 돈다 (#169 실물 0.22rad/s, 팔 배터리를 얹고는 0.4에서 덜 돎)
TURN_MIN_SPEED_RAD_S = 0.6
# 미끄러짐·바퀴 멈춤에도 끝나게: 예상 시간의 이만큼 + 여유
TURN_TIME_MARGIN = 2.0
TURN_TIME_EXTRA_S = 1.0
# 거리로 끝내는 앞으로 가기: 30%로 느려져도 다 가게 예상 시간의 이만큼 + 여유
MOVE_TIME_MARGIN = 3.5
MOVE_TIME_EXTRA_S = 1.0
# 거리 목표까지 이만큼 남으면 끝 (보낸 속도 × 0.1초 tick의 반쯤)
MOVE_TOLERANCE_M = 0.01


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
    REACHED = "reached"
    """회전이 목표 각도에 닿았다."""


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
    blocked: bool = False
    """이번 tick에 앞 장애물(obstacle·blind_spot) 때문에 앞으로 못 갔다 (조이스틱 알림용)."""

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
        self._turned = 0.0
        self._last_tick = 0.0
        self._last_wz = 0.0
        self._driven = 0.0
        self._last_vx = 0.0
        self._closest: float | None = None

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
        self._turned = 0.0
        self._last_tick = now
        self._last_wz = 0.0
        self._driven = 0.0
        self._last_vx = 0.0
        self._closest = None

    def renew(self, motion: Motion, now: float) -> None:
        """조이스틱 조종(Motion.continuous)을 이어 간다 (#205).

        지금도 조종 중이면 속도와 끝나는 시간만 바꾸고, 장애물 판단 기억(사각지대·깜빡임)과
        막혀 서 있던 시간은 그대로 둔다. 조종 중이 아니면(처음, 다른 명령 뒤) start()와 같다.
        """
        current = self._motion
        if current is None or not current.continuous or not motion.continuous:
            self.start(motion, now)
            return
        if motion.kind is MotionKind.STOP:
            self.stop()
            return
        self._motion = motion
        self._started_at = now
        if not motion.uses_obstacle_check:
            self._blocked_since = None  # 뒤·옆·회전은 막힘을 세지 않는다

    def stop(self) -> Motion | None:
        """멈춤. 진행 중이던 움직임을 돌려준다 (없으면 None)."""
        previous, self._motion = self._motion, None
        self._blocked_since = None
        return previous

    def tick(
        self, reading: ObstacleReading | None, now: float, yaw_rate: float | None = None
    ) -> Tick:
        """yaw_rate: 자이로로 잰 지난 tick 동안의 회전 속도 (rad/s, 왼쪽 +). 모르면 None."""
        motion = self._motion
        if motion is None:
            return IDLE
        if motion.kind is MotionKind.TURN and motion.angle_rad:
            return self._turn_tick(motion, now, yaw_rate)
        by_distance = motion.distance_m > 0 and motion.uses_obstacle_check
        if by_distance:
            self._driven += self._last_vx * (now - self._last_tick)
            self._last_tick = now
            if self._driven >= motion.distance_m - MOVE_TOLERANCE_M:
                self.stop()
                return Tick(0.0, 0.0, Finish.REACHED.value, Finish.REACHED, motion)
        limit_s = (
            motion.duration_s * MOVE_TIME_MARGIN + MOVE_TIME_EXTRA_S
            if by_distance
            else motion.duration_s
        )
        if now - self._started_at >= limit_s:
            self.stop()
            return Tick(0.0, 0.0, Finish.TIME_UP.value, Finish.TIME_UP, motion)
        if not motion.uses_obstacle_check:
            return Tick(
                motion.linear_x, motion.angular_z, motion.kind.value, linear_y=motion.linear_y
            )

        decision = self._gate.decide(reading, now)
        if reading is not None and reading.center_m is not None:
            if self._closest is None or reading.center_m < self._closest:
                self._closest = reading.center_m
        reason = _reason_text(decision.reason)
        ratio = min(max(float(decision.ratio), 0.0), 1.0)
        blocked = ratio == 0.0 and reason in BLOCKING_REASONS
        # 조이스틱(continuous)은 막혀도 끝내지 않고 blocked로 바로 알린다.
        # 손을 떼거나(stop) 0.5초 동안 drive가 안 오면 TIME_UP으로 끝난다.
        if blocked and not motion.continuous:
            if self._blocked_since is None:
                self._blocked_since = now
            elif now - self._blocked_since >= self._hold_s:
                self.stop()
                return Tick(0.0, 0.0, reason, Finish.BLOCKED, motion)
        elif not blocked:
            self._blocked_since = None
        self._last_vx = motion.linear_x * ratio
        # 옆 속도도 같이 줄인다 (조이스틱으로 앞+옆을 같이 줄 때, #205)
        return Tick(
            motion.linear_x * ratio,
            motion.angular_z,
            reason,
            linear_y=motion.linear_y * ratio,
            blocked=blocked,
        )

    def _turn_tick(self, motion: Motion, now: float, yaw_rate: float | None) -> Tick:
        rate = self._last_wz if yaw_rate is None else yaw_rate
        self._turned += rate * (now - self._last_tick)
        self._last_tick = now
        sign = 1.0 if motion.angle_rad > 0 else -1.0
        remaining = abs(motion.angle_rad) - sign * self._turned
        if remaining <= TURN_TOLERANCE_RAD:
            self.stop()
            return Tick(0.0, 0.0, Finish.REACHED.value, Finish.REACHED, motion)
        if now - self._started_at >= motion.duration_s * TURN_TIME_MARGIN + TURN_TIME_EXTRA_S:
            self.stop()
            return Tick(0.0, 0.0, Finish.TIME_UP.value, Finish.TIME_UP, motion)
        speed = abs(motion.angular_z)
        if remaining < TURN_SLOW_RAD:
            speed = min(speed, max(TURN_MIN_SPEED_RAD_S, remaining * TURN_SLOW_GAIN))
        self._last_wz = sign * speed
        return Tick(0.0, self._last_wz, motion.kind.value)

    @property
    def closest_m(self) -> float | None:
        """지금(또는 방금 끝난) 앞으로 가기에서 본 가장 가까운 앞 가운데 거리 (로그용)."""
        return self._closest

    @property
    def turned_rad(self) -> float:
        """지금 회전에서 지금까지 돈 각도 (왼쪽 +, 로그용)."""
        return self._turned
