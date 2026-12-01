"""속도 명령이 끊기면 멈춤을 보내야 하는지 정한다 (#90).

Hiwonder controller는 마지막으로 받은 속도를 계속 유지한다. 그래서 바퀴에 명령을 보내던
노드가 죽으면 차가 계속 굴러간다. 정상 노드는 움직이는 동안 0.1초마다 명령을 보내므로,
"움직이라는 명령이 오다가 한동안 아무 명령도 없다"면 보내던 노드가 죽은 것으로 본다.

ROS에 접근하지 않는다. 명령이 온 시각과 움직임 여부만 받으므로 가짜 시각으로 테스트한다.
"""

from __future__ import annotations

from dataclasses import dataclass

# 정상 노드의 명령 간격(0.1초)의 5배. 0.15m/s로 가던 차는 그동안 약 7.5cm 더 간다.
DEFAULT_TIMEOUT_S = 0.5
# 이보다 작은 속도는 0으로 본다 (실수 계산 오차).
ZERO_SPEED_EPS = 1e-6


def is_moving(linear_x: float, linear_y: float, angular_z: float) -> bool:
    """속도 명령이 바퀴를 움직이는지. 메카넘이라 옆으로 가기(linear_y)도 본다."""
    return any(abs(v) > ZERO_SPEED_EPS for v in (linear_x, linear_y, angular_z))


@dataclass(frozen=True)
class WatchdogConfig:
    timeout_s: float = DEFAULT_TIMEOUT_S

    def __post_init__(self) -> None:
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")


class CmdVelWatchdog:
    """마지막 명령이 '움직여'였는데 timeout_s 넘게 새 명령이 없으면 멈춤을 알린다."""

    def __init__(self, config: WatchdogConfig | None = None) -> None:
        self._cfg = config or WatchdogConfig()
        self._moving = False
        self._last_command = 0.0
        self._trips = 0

    @property
    def moving(self) -> bool:
        return self._moving

    @property
    def trips(self) -> int:
        """지금까지 멈춤을 보낸 횟수."""
        return self._trips

    def on_command(self, moving: bool, now: float) -> None:
        self._moving = moving
        self._last_command = now

    def check(self, now: float) -> bool:
        """지금 멈춤 명령을 보내야 하면 True. 한 번 끊길 때마다 한 번만 True다."""
        if not self._moving or now - self._last_command <= self._cfg.timeout_s:
            return False
        self._moving = False
        self._trips += 1
        return True
