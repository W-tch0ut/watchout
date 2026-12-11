"""앞이 막혔을 때 메카넘 바퀴로 옆으로 비켜 가는 판단 (#94).

모터에 접근하지 않는다. 장애물 거리(ObstacleReading)와 시각만 받아 "옆 속도(m/s)"를 돌려준다.
ROS 규칙대로 옆 속도 +는 왼쪽이다.

흐름
1. begin(): 왼쪽·오른쪽 중 더 비어 보이는 쪽을 고른다. 양쪽 다 막혔으면 시작하지 않는다.
2. update(): 그쪽으로 일정한 속도로 간다. 간 거리는 속도 x 시간으로 어림한다.
   - 가는 쪽이 가까이 막히면 → 앞도 막혔으면 포기 (blocked), 앞이 뚫렸으면 거기서 끝
     (2026-12-09 실물: 물건을 비켜 앞이 뚫렸는데 옆에 다른 것이 보여 포기하고 섰다)
   - 앞이 뚫리면 → 차 폭 여유만큼 조금 더 간 뒤 끝
   - 최대 거리를 가도 앞이 안 뚫리면 → 포기 (blocked)

한계: 카메라는 앞(좌우 약 29도)만 본다. 차 바로 옆은 보지 못하므로 이동 거리를 짧게 제한한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from car.obstacle_sensor import ObstacleReading

# 집 안 시험용 옆걸음 속도 상한
MAX_ALLOWED_SIDE_SPEED_MPS = 0.15
# 2026-11-30 바닥 시험(#97)에서 0.15m/s로 성공
DEFAULT_SIDE_SPEED_MPS = 0.15
# 차 바로 옆은 카메라가 못 보므로 한 번에 이만큼만 비킨다. 폭 약 45cm 물건이 길 가운데 있으면
# 물건 반 폭 + 길 반 폭(0.20m) + 여유는 가야 한다. 0.30m에서 포기해 물건 앞에 섰음 (2026-12-09 실물)
DEFAULT_MAX_SHIFT_M = 0.50
# 앞이 뚫린 뒤 더 비키는 거리.
# 카메라 "가운데 길"(폭 30cm) 밖으로 나간 직후는 차 모서리가 걸릴 수 있다.
DEFAULT_EXTRA_SHIFT_M = 0.10
# 가운데 장애물이 이보다 가까우면 앞이 막힌 것으로 본다. 멈춤 거리(40cm)보다 조금 크게 잡아
# 막힘·뚫림이 거리 값 흔들림으로 왔다 갔다 하지 않게 한다.
DEFAULT_BLOCKED_DISTANCE_M = 0.50
# 가는 쪽 장애물이 이보다 가까우면 그쪽으로 가지 않는다.
DEFAULT_SIDE_CLEAR_M = 0.50
# 속도 x 시간 계산의 소수점 오차 (0.1 x 2.5가 0.25보다 아주 조금 작게 나오는 것)
DISTANCE_EPS_M = 1e-9


class Side(Enum):
    """값은 옆 속도의 부호 (ROS: + 왼쪽)."""

    LEFT = 1
    RIGHT = -1


@dataclass(frozen=True)
class SidestepConfig:
    side_speed_mps: float = DEFAULT_SIDE_SPEED_MPS
    max_shift_m: float = DEFAULT_MAX_SHIFT_M
    extra_shift_m: float = DEFAULT_EXTRA_SHIFT_M
    blocked_distance_m: float = DEFAULT_BLOCKED_DISTANCE_M
    side_clear_m: float = DEFAULT_SIDE_CLEAR_M

    def __post_init__(self) -> None:
        if not 0 < self.side_speed_mps <= MAX_ALLOWED_SIDE_SPEED_MPS:
            raise ValueError(f"side_speed_mps must be in (0, {MAX_ALLOWED_SIDE_SPEED_MPS}]")
        if not 0 <= self.extra_shift_m < self.max_shift_m:
            raise ValueError("need 0 <= extra_shift_m < max_shift_m")
        if self.blocked_distance_m <= 0 or self.side_clear_m <= 0:
            raise ValueError("distances must be positive")


def side_distance(reading: ObstacleReading, side: Side) -> float | None:
    return reading.left_m if side is Side.LEFT else reading.right_m


def is_side_clear(reading: ObstacleReading, side: Side, clear_m: float) -> bool:
    distance = side_distance(reading, side)
    return distance is None or distance > clear_m


def choose_side(
    reading: ObstacleReading,
    prefer: Side,
    clear_m: float,
    blocked: frozenset[Side] = frozenset(),
) -> Side | None:
    """비어 있는 쪽을 고른다. 둘 다 비었으면 더 멀리까지 빈 쪽, 같으면 prefer 쪽.

    blocked: 카메라에는 안 보이지만 막혔다고 아는 쪽 (예: 차 옆으로 지나간 장애물, #97).
    """
    open_sides = [
        s
        for s in (prefer, _other(prefer))
        if s not in blocked and is_side_clear(reading, s, clear_m)
    ]
    if not open_sides:
        return None
    return max(open_sides, key=lambda s: _room(side_distance(reading, s)))


def _other(side: Side) -> Side:
    return Side.RIGHT if side is Side.LEFT else Side.LEFT


def _room(distance: float | None) -> float:
    # 아무것도 안 보이면 가장 넓다고 본다. max()는 같으면 앞의 것(prefer)을 고른다.
    return float("inf") if distance is None else distance


class Sidestep:
    """한 번의 옆걸음. begin()으로 시작해 update()가 None을 줄 때까지 따른다."""

    def __init__(self, config: SidestepConfig | None = None) -> None:
        self._cfg = config or SidestepConfig()
        self._side: Side | None = None
        self._started_at = 0.0
        self._cleared_at_m: float | None = None
        self._blocked = False
        self._paused_at: float | None = None

    @property
    def active(self) -> bool:
        return self._side is not None

    @property
    def blocked(self) -> bool:
        """마지막 옆걸음이 막혀서 포기했는지."""
        return self._blocked

    @property
    def side(self) -> Side | None:
        return self._side

    def is_path_blocked(self, reading: ObstacleReading) -> bool:
        return reading.center_m is not None and reading.center_m <= self._cfg.blocked_distance_m

    def begin(
        self,
        reading: ObstacleReading,
        prefer: Side,
        now: float,
        blocked: frozenset[Side] = frozenset(),
    ) -> bool:
        """비어 있는 쪽이 있으면 시작하고 True. 없으면 blocked가 되고 False."""
        side = choose_side(reading, prefer, self._cfg.side_clear_m, blocked)
        self._blocked = side is None
        self._side = side
        self._started_at = now
        self._cleared_at_m = None
        self._paused_at = None
        return side is not None

    def cancel(self) -> None:
        self._side = None

    def pause(self, now: float) -> None:
        """차가 서 있다 (거리 정보가 끊김 등). 다음 update()까지의 시간은 간 거리에 넣지 않는다."""
        if self._side is not None and self._paused_at is None:
            self._paused_at = now

    def update(self, reading: ObstacleReading, now: float) -> float | None:
        """옆 속도(m/s)를 준다. 끝났거나 포기했으면 None (포기는 blocked로 구분)."""
        if self._side is None:
            return None
        cfg = self._cfg
        if self._paused_at is not None:
            self._started_at += now - self._paused_at
            self._paused_at = None
        shifted = cfg.side_speed_mps * (now - self._started_at)
        if not is_side_clear(reading, self._side, cfg.side_clear_m):
            # 더 못 비킨다. 앞이 이미 뚫렸으면 여유를 덜 가졌어도 비키기는 끝난 것이다
            return self._finish(blocked=self.is_path_blocked(reading))
        if self.is_path_blocked(reading):
            self._cleared_at_m = None
            if shifted >= cfg.max_shift_m - DISTANCE_EPS_M:
                return self._finish(blocked=True)
        else:
            if self._cleared_at_m is None:
                self._cleared_at_m = shifted
            extra = shifted - self._cleared_at_m
            if (
                extra >= cfg.extra_shift_m - DISTANCE_EPS_M
                or shifted >= cfg.max_shift_m - DISTANCE_EPS_M
            ):
                return self._finish(blocked=False)
        return self._side.value * cfg.side_speed_mps

    def _finish(self, blocked: bool) -> None:
        self._side = None
        self._blocked = blocked
        return None
