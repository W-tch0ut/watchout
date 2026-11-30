"""시야 밖으로 지나간 옆 장애물을 잠시 기억한다 (#97).

카메라는 앞(좌우 약 29도)만 본다. 가까운 옆 장애물은 차가 다가가면 시야 밖(차 바로 옆)으로
사라지지만, 실제로는 아직 차 옆에 있다. 이때 그쪽으로 꺾거나 옆걸음하면 차 모서리가 부딪힌다.
그래서 "가까이 보이던 옆 장애물이 사라졌다"면, 차가 그 장애물을 다 지나갈 만큼 앞으로 갈 때까지
그쪽을 막힌 것으로 본다.

모터에 접근하지 않는다. 장애물 거리와 "지금까지 앞으로 간 거리"만 받는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from car.obstacle_sensor import ObstacleReading
from car.sidestep import Side, side_distance

# 옆 장애물이 이보다 가까이 보이다가 사라지면 차 옆에 있다고 본다.
DEFAULT_NEAR_M = 0.50
# 사라진 장애물을 지나 이만큼 더 가야 잊는다. 차 길이(약 25cm) + 여유.
DEFAULT_PASS_MARGIN_M = 0.30


@dataclass(frozen=True)
class SideMemoryConfig:
    near_m: float = DEFAULT_NEAR_M
    pass_margin_m: float = DEFAULT_PASS_MARGIN_M

    def __post_init__(self) -> None:
        if self.near_m <= 0 or self.pass_margin_m < 0:
            raise ValueError("near_m must be positive and pass_margin_m not negative")


class SideMemory:
    def __init__(self, config: SideMemoryConfig | None = None) -> None:
        self._cfg = config or SideMemoryConfig()
        # 쪽마다: 가까이 보이던 장애물이 "앞으로 간 거리 몇 m까지" 차 옆에 있는지
        self._near_until: dict[Side, float] = {}
        self._beside_until: dict[Side, float] = {}

    def reset(self) -> None:
        self._near_until.clear()
        self._beside_until.clear()

    def observe(self, reading: ObstacleReading, traveled_m: float) -> None:
        """새 장애물 거리를 본다. traveled_m: 시작부터 앞으로 간 거리(m), 줄어들지 않는다."""
        for side in Side:
            distance = side_distance(reading, side)
            if distance is not None and distance <= self._cfg.near_m:
                # 그 장애물을 다 지나는 지점. 가까워질수록 같은 지점을 가리킨다.
                self._near_until[side] = traveled_m + distance + self._cfg.pass_margin_m
            elif side in self._near_until:
                # 가까이 보이던 것이 사라졌다(시야 밖) → 차 옆에 있다고 본다.
                until = self._near_until.pop(side)
                self._beside_until[side] = max(self._beside_until.get(side, 0.0), until)

    def is_beside(self, side: Side, traveled_m: float) -> bool:
        return traveled_m < self._beside_until.get(side, 0.0)

    def blocked_sides(self, traveled_m: float) -> frozenset[Side]:
        return frozenset(s for s in Side if self.is_beside(s, traveled_m))
