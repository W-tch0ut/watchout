"""조이스틱 조종(drive, #205)을 받을 때 차 노드가 지키는 두 가지.

폰은 손가락이 닿아 있는 동안 drive를 0.15초마다(1초에 약 7번) 보낸다. 그래서
1. **같은 답을 되풀이하지 않는다**: "조종 중", "장애물 때문에 못 가요",
   "낙상 확인 중이라 멈춤만 받아요" 같은 상태(status)를 메시지마다 보내면
   폰 기록·소리 안내가 넘친다. 같은 말은 REPORT_GAP_S에 한 번만 보낸다.
2. **멈춤 뒤에 늦게 온 drive는 버린다**: drive는 버려도 되는 QoS 0으로 오고
   멈춤(stop)은 QoS 1로 와서, 드물게 손을 뗀 뒤의 stop보다 그 전 drive가 늦게 도착할 수 있다.
   그 drive를 받으면 멈춘 차가 0.5초 다시 움직인다.
   그래서 마지막 stop의 시각(ts, 폰 시계)보다 이른 drive는 버린다.

ROS·MQTT를 모르는 순수한 판단이라 차 없이 테스트한다 (car/tests/test_drive_guard.py).
"""

from __future__ import annotations

from demo.protocol import DRIVE_CMD, Command

# 같은 상태 문구를 다시 보내기까지 기다리는 시간
REPORT_GAP_S = 2.0


class DriveGuard:
    """스레드 안전하지 않다. 차 노드의 lock 안에서 쓴다."""

    def __init__(self, report_gap_s: float = REPORT_GAP_S) -> None:
        self._gap = report_gap_s
        self._last_stop_ts = 0
        self._last_msg: str | None = None
        self._last_at = 0.0

    def on_stop(self, cmd: Command) -> None:
        """멈춤을 받았다. 폰이 보낸 시각을 기억한다 (시각이 없으면 아무것도 안 한다)."""
        if cmd.ts > self._last_stop_ts:
            self._last_stop_ts = cmd.ts
        self.reset_reports()

    def is_stale(self, cmd: Command) -> bool:
        """이 drive가 마지막 멈춤보다 먼저 보낸 것인가. 시각이 없으면 버리지 않는다."""
        return cmd.cmd == DRIVE_CMD and 0 < cmd.ts <= self._last_stop_ts

    def should_report(self, msg: str, now: float) -> bool:
        """이 문구를 지금 폰에 보낼까. 바로 전과 다른 말이거나 REPORT_GAP_S가 지났으면 True."""
        if msg == self._last_msg and now - self._last_at < self._gap:
            return False
        self._last_msg = msg
        self._last_at = now
        return True

    def reset_reports(self) -> None:
        """다음 문구는 같은 말이어도 바로 보낸다 (조종을 새로 시작할 때)."""
        self._last_msg = None
