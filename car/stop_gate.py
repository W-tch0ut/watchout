"""멈춤 뒤에 멈춤 전에 계산한 속도가 나가지 않게 막는 문 (#182).

차 노드의 타이머(ROS 스레드)는 0.1초마다 보낼 속도를 계산하고, 멈춤(MQTT 스레드)은 언제든
0을 보낸다.
타이머가 계산한 뒤 보내기 전에 멈춤이 끼어들면, 0 뒤에 이전 속도가 나가 다음 tick까지 차가 더
움직였다 (Hiwonder 컨트롤러는 마지막 속도를 붙잡는다). 그래서:

- 타이머는 속도를 계산할 때 `ticket()`으로 지금 멈춤 번호를 받아 두고, `send(ticket, ...)`로 보낸다.
- `stop()`은 멈춤 번호를 올리고 0을 보낸다. 번호가 바뀐 뒤의 `send`는 버린다.
- 번호 확인과 보내기, 번호 올리기와 0 보내기는 같은 잠금 안에서 해서 서로 끼어들 수 없다.

ROS 없이 테스트할 수 있게 보내는 함수(publish)만 받는다.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

Publish = Callable[[float, float, float], None]
STOP = (0.0, 0.0, 0.0)


class StopGate:
    def __init__(self, publish: Publish) -> None:
        self._publish = publish
        self._lock = threading.Lock()
        self._stops = 0

    def ticket(self) -> int:
        """지금 멈춤 번호. 속도를 계산할 때 받아 두었다가 send에 넘긴다."""
        with self._lock:
            return self._stops

    def send(self, ticket: int, velocity: tuple[float, float, float]) -> bool:
        """그사이 멈춤이 없었으면 보내고 True, 있었으면 버리고 False."""
        with self._lock:
            if ticket != self._stops:
                return False
            self._publish(*velocity)
            return True

    def stop(self, repeat: int) -> None:
        """멈춤 번호를 올리고 0을 repeat번 보낸다 (그 전에 받은 ticket의 send는 모두 버려진다)."""
        if repeat < 1:
            raise ValueError("repeat must be >= 1")
        with self._lock:
            self._stops += 1
            for _ in range(repeat):
                self._publish(*STOP)
