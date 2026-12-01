"""앞으로 갈 때 장애물 거리를 보고 얼마나 빨리 가도 되는지 정한다.

모터에는 접근하지 않는다. ObstacleReading을 받아 "속도 비율(0~1)과 이유"만 돌려주므로
가짜 거리 값으로 테스트할 수 있다. 실제 모터 명령은 이 비율에 최고 속도를 곱해 만든다.

판단 순서 (위에서부터, 하나라도 걸리면 그 결과를 쓴다)
1. 거리 값이 없거나 오래됐다 → 멈춤 (카메라 멈춤·통신 끊김 대비)
   (감속 거리 안에서 본 장애물이 사진 한두 장에서 사라지면 잠깐은 그대로 있다고 본다, #97)
2. 가까이 있던 장애물이 사라졌다 → 멈춤 유지 (카메라는 15~20cm 안을 못 본다)
3. 가운데 장애물이 멈춤 거리 안 → 멈춤
4. 감속 거리 안 → 거리에 비례해 느리게
5. 그 밖 → 정상 속도

앞으로 갈 때만 쓴다. 뒤쪽에는 카메라가 없다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from car.obstacle_sensor import ObstacleReading

# 2026-11-30 실제 차 시험(#79): 15cm부터 거리를 못 잼 → 사각지대에 들어가기 전에 멈춘다.
DEFAULT_STOP_DISTANCE_M = 0.40
# 미리 속도를 줄이면 멈출 때 덜 밀린다.
DEFAULT_SLOW_DISTANCE_M = 0.70
# 멈춤 거리 바로 앞에서의 속도 비율. 0이면 멈춤 거리에 닿기 전에 서 버린다.
DEFAULT_MIN_SPEED_RATIO = 0.3
# 마지막으로 본 가운데 장애물이 이보다 가까웠는데 사라지면 사각지대로 들어갔다고 본다.
# 카메라가 확실히 재는 가장 가까운 거리(20cm)보다 조금 크게 잡는다.
DEFAULT_BLIND_DISTANCE_M = 0.30
# 카메라는 1초에 15장을 보낸다. 이보다 오래된 값은 믿지 않는다.
DEFAULT_MAX_AGE_S = 0.5
# 감속 거리 안에서 본 가운데 장애물은 이 시간 동안 "아직 있다"고 본다.
# 물병이 길 가장자리에 걸치면 사진마다 길 안·밖이 바뀌어, 사라진 한 장 사이에 차가 가속했다 (#97).
DEFAULT_HOLD_S = 0.3

FULL_SPEED = 1.0
STOPPED = 0.0


class Reason(Enum):
    CLEAR = "clear"
    SLOW = "slow"
    OBSTACLE = "obstacle"
    BLIND_SPOT = "blind_spot"
    NO_DATA = "no_data"


@dataclass(frozen=True)
class SpeedDecision:
    ratio: float
    """최고 속도에 곱할 비율. 0이면 멈춤."""
    reason: Reason

    @property
    def is_stop(self) -> bool:
        return self.ratio == STOPPED


@dataclass(frozen=True)
class StopPolicyConfig:
    stop_distance_m: float = DEFAULT_STOP_DISTANCE_M
    slow_distance_m: float = DEFAULT_SLOW_DISTANCE_M
    min_speed_ratio: float = DEFAULT_MIN_SPEED_RATIO
    blind_distance_m: float = DEFAULT_BLIND_DISTANCE_M
    max_age_s: float = DEFAULT_MAX_AGE_S
    hold_s: float = DEFAULT_HOLD_S

    def __post_init__(self) -> None:
        if self.hold_s < 0:
            raise ValueError("hold_s must not be negative")
        if not 0 < self.stop_distance_m < self.slow_distance_m:
            raise ValueError("need 0 < stop_distance_m < slow_distance_m")
        if not 0 < self.min_speed_ratio <= FULL_SPEED:
            raise ValueError("min_speed_ratio must be in (0, 1]")
        if self.blind_distance_m <= 0 or self.max_age_s <= 0:
            raise ValueError("blind_distance_m and max_age_s must be positive")


class StopPolicy:
    """장애물 거리 → 속도 비율.

    사각지대 판단 때문에 이전 값을 기억한다. 사각지대로 멈춘 뒤에는 장애물이 다시
    충분히 멀리 보이거나 reset()을 부를 때까지 계속 멈춘다. 장애물이 정말 치워졌는지
    카메라로는 알 수 없기 때문이다.
    """

    def __init__(self, config: StopPolicyConfig | None = None) -> None:
        self._config = config or StopPolicyConfig()
        self._near_seen = False
        self._held_m: float | None = None
        self._held_at = 0.0

    def reset(self) -> None:
        """사각지대·깜빡임 기억을 지운다.

        뒤로 물러나거나 옆으로 비킨 뒤, 또는 사람이 확인한 뒤에 부른다.
        """
        self._near_seen = False
        self._held_m = None

    def decide(self, reading: ObstacleReading | None, now: float) -> SpeedDecision:
        cfg = self._config
        if reading is None or reading.age(now) > cfg.max_age_s:
            return SpeedDecision(STOPPED, Reason.NO_DATA)

        distance = self._steady_center(reading.center_m, now)
        if distance is None:
            if self._near_seen:
                return SpeedDecision(STOPPED, Reason.BLIND_SPOT)
            return SpeedDecision(FULL_SPEED, Reason.CLEAR)

        self._near_seen = distance <= cfg.blind_distance_m
        if distance <= cfg.stop_distance_m:
            return SpeedDecision(STOPPED, Reason.OBSTACLE)
        if distance < cfg.slow_distance_m:
            span = cfg.slow_distance_m - cfg.stop_distance_m
            ratio = cfg.min_speed_ratio + (FULL_SPEED - cfg.min_speed_ratio) * (
                (distance - cfg.stop_distance_m) / span
            )
            return SpeedDecision(ratio, Reason.SLOW)
        return SpeedDecision(FULL_SPEED, Reason.CLEAR)

    def _steady_center(self, measured: float | None, now: float) -> float | None:
        """가까이 본 장애물이 잠깐 사라지거나 멀어 보여도 hold_s 동안은 그 거리를 쓴다.

        사각지대 거리 안에서 사라진 것은 붙잡지 않는다. 그것은 사각지대 판단이 맡는다.
        """
        cfg = self._config
        if measured is not None and measured < cfg.slow_distance_m:
            if measured > cfg.blind_distance_m:
                self._held_m, self._held_at = measured, now
            else:
                self._held_m = None
            return measured
        if self._held_m is not None and now - self._held_at <= cfg.hold_s:
            return self._held_m
        self._held_m = None
        return measured
