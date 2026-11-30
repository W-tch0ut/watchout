"""장애물 센서의 공통 틀.

주행 코드는 이 틀만 보고 "앞에 무엇이 얼마나 가까이 있는지"를 묻는다.
지금은 뎁스 카메라(DepthObstacleSensor)가 이 틀을 채우고, 나중에 라이다를 달면
같은 틀로 라이다 센서를 만들어 바꿔 끼운다. 주행 코드는 고치지 않아도 된다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ObstacleReading:
    """한 번 잰 장애물 거리.

    거리는 차 앞쪽 방향으로 잰 미터 값이다. 그 방향에서 장애물을 못 찾았으면 None이다.
    None은 "비어 있음"이 아니라 "못 찾음"이므로, unknown_ratio와 함께 판단해야 한다.
    """

    stamp: float
    """잰 시각(초)."""
    left_m: float | None
    """차가 지나갈 길보다 왼쪽에서 가장 가까운 장애물까지의 거리."""
    center_m: float | None
    """차가 지나갈 길 위에서 가장 가까운 장애물까지의 거리."""
    right_m: float | None
    """차가 지나갈 길보다 오른쪽에서 가장 가까운 장애물까지의 거리."""
    unknown_ratio: float
    """차 가까운 영역에서 거리를 못 잰 비율(0~1). 반짝이는 바닥, 너무 가까운 물체, 검은 물체."""

    def nearest_m(self) -> float | None:
        """세 방향 중 가장 가까운 장애물까지의 거리."""
        values = [d for d in (self.left_m, self.center_m, self.right_m) if d is not None]
        return min(values) if values else None

    def age(self, now: float) -> float:
        return now - self.stamp


class ObstacleSensor(ABC):
    """장애물 센서. 뎁스 카메라, 라이다 등이 이 틀을 따른다."""

    @abstractmethod
    def latest(self) -> ObstacleReading | None:
        """가장 최근에 잰 값. 아직 한 번도 못 쟀으면 None."""

    def fresh(self, now: float, max_age_s: float) -> ObstacleReading | None:
        """max_age_s보다 오래되지 않은 값만 돌려준다.

        센서가 멈추거나 연결이 끊기면 None이 된다. 주행 코드는 None을 받으면 멈춰야 한다.
        """
        reading = self.latest()
        if reading is None or reading.age(now) > max_age_s:
            return None
        return reading
