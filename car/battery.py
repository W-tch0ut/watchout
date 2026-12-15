"""차 배터리 전압 → 남은 양(%) 계산과 보낼 때 고르기. ROS·MQTT 없이 테스트한다.

바퀴 보드(Hiwonder ros_robot_controller)가 배터리 전압을 mV로 알려 준다. 우리 차는 2셀 리튬
배터리(7.4V)라 다 차면 약 8.4V, 6.8V 아래는 거의 비었다고 본다(2026-12-04 실물: 7.3V일 때
팔을 든 차가 거의 안 움직였음, 이 계산으로 약 30%).
전압은 바퀴가 돌 때 잠깐 떨어지므로 최근 값을 평균 낸다.
"""

from __future__ import annotations

from collections import deque

FULL_MV = 8400  # 100%
EMPTY_MV = 6800  # 0%
# 2셀 배터리로 볼 수 있는 범위. 밖이면(0, 보드 오류 등) 버린다.
VALID_MV = (5000, 9500)
AVERAGE_OF = 10  # 최근 몇 번 값을 평균 낼지
PUBLISH_EVERY_S = 10.0  # 몇 초마다 보낼지


def battery_percent(mv: float) -> int:
    """전압(mV) → 0~100%. 8.4V~6.8V 사이를 곧게 나눈다 (대략 값)."""
    ratio = (mv - EMPTY_MV) / (FULL_MV - EMPTY_MV)
    return max(0, min(100, round(ratio * 100)))


class BatteryReporter:
    """받은 전압을 모아 두고, 보낼 때가 되면 (평균 mV, %)를 돌려준다.

    처음 값은 바로 보내고, 그 뒤로는 PUBLISH_EVERY_S마다 보낸다.
    """

    def __init__(self, every_s: float = PUBLISH_EVERY_S, average_of: int = AVERAGE_OF) -> None:
        self._every_s = every_s
        self._recent: deque[float] = deque(maxlen=average_of)
        self._last_sent: float | None = None

    def on_voltage(self, mv: float) -> bool:
        """전압 하나를 받는다. 이상한 값이면 버리고 False."""
        if not (VALID_MV[0] <= mv <= VALID_MV[1]):
            return False
        self._recent.append(float(mv))
        return True

    def due(self, now: float) -> tuple[int, int] | None:
        """지금 보낼 값 (mV, %). 받은 값이 없거나 아직 때가 아니면 None."""
        if not self._recent:
            return None
        if self._last_sent is not None and now - self._last_sent < self._every_s:
            return None
        self._last_sent = now
        mv = sum(self._recent) / len(self._recent)
        return round(mv), battery_percent(mv)
