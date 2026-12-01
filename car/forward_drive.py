"""앞으로 가다가 장애물 앞에서 멈추는 주행 판단.

모터에는 접근하지 않는다. 시작·멈춤 명령과 장애물 거리를 받아 "지금 낼 앞쪽 속도(m/s)"만
돌려준다. 실제 차 연결은 car/obstacle_stop_node.py가 한다.

판단 순서 (위에서부터)
1. 사람이 멈춤을 눌렀다 → 멈춤 (가장 먼저)
2. 시작 전이다 → 멈춤
3. 최대 주행 시간이 지났다 → 멈춤 (시험 중 차가 멀리 가 버리지 않게)
4. StopPolicy (거리 없음·사각지대·장애물·감속)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from car.obstacle_sensor import ObstacleReading
from car.stop_policy import StopPolicy

# 집 안 시험용 상한. 이보다 빠르면 멈춤 거리(40cm) 안에서 못 설 수 있다.
MAX_ALLOWED_SPEED_MPS = 0.3
DEFAULT_SPEED_MPS = 0.15
DEFAULT_MAX_RUN_S = 15.0


class DriveState(Enum):
    IDLE = "idle"
    DRIVING = "driving"
    USER_STOP = "user_stop"
    TIME_LIMIT = "time_limit"


@dataclass(frozen=True)
class DriveCommand:
    speed_mps: float
    reason: str

    @property
    def is_stop(self) -> bool:
        return self.speed_mps == 0.0


class ForwardDrive:
    def __init__(
        self,
        policy: StopPolicy | None = None,
        max_speed_mps: float = DEFAULT_SPEED_MPS,
        max_run_s: float = DEFAULT_MAX_RUN_S,
    ) -> None:
        if not 0 < max_speed_mps <= MAX_ALLOWED_SPEED_MPS:
            raise ValueError(f"max_speed_mps must be in (0, {MAX_ALLOWED_SPEED_MPS}]")
        if max_run_s <= 0:
            raise ValueError("max_run_s must be positive")
        self._policy = policy or StopPolicy()
        self._max_speed = max_speed_mps
        self._max_run_s = max_run_s
        self._state = DriveState.IDLE
        self._started_at = 0.0

    @property
    def state(self) -> DriveState:
        return self._state

    def start(self, now: float) -> None:
        """앞으로 가기 시작. 사각지대 기억도 새로 시작한다."""
        self._policy.reset()
        self._state = DriveState.DRIVING
        self._started_at = now

    def stop(self) -> None:
        """사람이 누르는 멈춤. 다시 start()할 때까지 움직이지 않는다."""
        self._state = DriveState.USER_STOP

    def update(self, reading: ObstacleReading | None, now: float) -> DriveCommand:
        if self._state is not DriveState.DRIVING:
            return DriveCommand(0.0, self._state.value)
        if now - self._started_at > self._max_run_s:
            self._state = DriveState.TIME_LIMIT
            return DriveCommand(0.0, self._state.value)
        decision = self._policy.decide(reading, now)
        return DriveCommand(self._max_speed * decision.ratio, decision.reason.value)
