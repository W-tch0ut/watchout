"""시야 위로 사라진 머리 위 장애물을 기억한다 (#104).

차에 단 로봇팔은 달리는 동안 바닥에서 35cm까지 올라온다. 아래는 뚫리고 위만 막힌 물건
(선반, 책상 아래)은 차는 지나가도 팔이 부딪힌다. 차 카메라는 낮아서 이런 물건이 멀리서는
보이다가, 가까이 가면 시야 위로 사라진다.

그래서 본 순간의 위치(앞쪽 끝 선분)를 "출발 자리 기준"으로 저장하고, 차가 움직인 만큼
(앞·옆·회전, 보낸 속도 명령으로 어림) 거꾸로 옮겨서 "지금 차 앞 몇 m에 있는지"를 계산한다.

잊는 때
- 차가 그 장애물을 다 지나갔을 때
- 다시 보일 거리인데 안 보일 때 (치워졌거나, 사람 다리처럼 움직이는 것이었음)
- 멀리 떨어졌을 때

모터·카메라에 접근하지 않는다. 좌표는 ROS 규칙(앞 +x, 왼쪽 +y, 반시계 회전 +)을 따른다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from car.depth_obstacle import DEFAULT_PATH_HALF_WIDTH_M
from car.obstacle_sensor import OverheadSighting

# 기억한 장애물이 차 뒤로 이만큼 지나가야 잊는다. 차 길이(약 25cm) + 여유.
DEFAULT_PASS_MARGIN_M = 0.30
# 다시 보일 거리보다 이만큼 더 멀어야 "안 보이면 없어진 것"으로 본다 (거리 오차 여유).
DEFAULT_VISIBLE_MARGIN_M = 0.10
# 차에서 이보다 멀어지면 잊는다.
DEFAULT_FORGET_DISTANCE_M = 2.0


@dataclass(frozen=True)
class Pose:
    """출발 자리 기준 차의 위치와 방향."""

    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0

    def to_world(self, forward: float, left: float) -> tuple[float, float]:
        """차 기준 점(앞, 왼쪽) → 출발 자리 기준 점."""
        c, s = math.cos(self.theta), math.sin(self.theta)
        return self.x + forward * c - left * s, self.y + forward * s + left * c

    def to_car(self, wx: float, wy: float) -> tuple[float, float]:
        """출발 자리 기준 점 → 차 기준 점(앞, 왼쪽)."""
        dx, dy = wx - self.x, wy - self.y
        c, s = math.cos(self.theta), math.sin(self.theta)
        return dx * c + dy * s, -dx * s + dy * c


class DeadReckoning:
    """보낸 속도 명령으로 차가 움직인 만큼을 어림한다 (바퀴 엔코더 없이).

    미끄러짐만큼 틀리지만, 머리 위 장애물을 지나가는 1m 안팎에서는 충분하다.
    """

    def __init__(self) -> None:
        self._pose = Pose()
        self._traveled_m = 0.0

    @property
    def pose(self) -> Pose:
        return self._pose

    @property
    def traveled_m(self) -> float:
        """시작부터 앞으로 간 거리. 줄어들지 않는다."""
        return self._traveled_m

    def reset(self) -> None:
        self._pose = Pose()
        self._traveled_m = 0.0

    def advance(self, linear_mps: float, side_mps: float, angular_radps: float, dt: float) -> None:
        if dt <= 0:
            return
        # 도는 도중의 가운데 방향으로 움직였다고 본다.
        mid = self._pose.theta + angular_radps * dt / 2
        c, s = math.cos(mid), math.sin(mid)
        self._pose = Pose(
            x=self._pose.x + (linear_mps * c - side_mps * s) * dt,
            y=self._pose.y + (linear_mps * s + side_mps * c) * dt,
            theta=self._pose.theta + angular_radps * dt,
        )
        self._traveled_m += abs(linear_mps) * dt


@dataclass(frozen=True)
class OverheadMemoryConfig:
    path_half_width_m: float = DEFAULT_PATH_HALF_WIDTH_M
    pass_margin_m: float = DEFAULT_PASS_MARGIN_M
    visible_margin_m: float = DEFAULT_VISIBLE_MARGIN_M
    forget_distance_m: float = DEFAULT_FORGET_DISTANCE_M

    def __post_init__(self) -> None:
        if self.path_half_width_m <= 0 or self.forget_distance_m <= 0:
            raise ValueError("path_half_width_m and forget_distance_m must be positive")
        if self.pass_margin_m < 0 or self.visible_margin_m < 0:
            raise ValueError("margins must not be negative")


@dataclass(frozen=True)
class _Remembered:
    left_end: tuple[float, float]
    right_end: tuple[float, float]
    visible_beyond_m: float


class OverheadMemory:
    def __init__(self, config: OverheadMemoryConfig | None = None) -> None:
        self._cfg = config or OverheadMemoryConfig()
        self._memory: _Remembered | None = None

    @property
    def remembering(self) -> bool:
        return self._memory is not None

    def reset(self) -> None:
        self._memory = None

    def observe(self, sighting: OverheadSighting | None, pose: Pose) -> None:
        """새로 본 것을 기억한다. 안 보였으면, 보여야 할 거리인지 따져 잊을지 정한다."""
        if sighting is not None:
            self._memory = _Remembered(
                left_end=pose.to_world(sighting.distance_m, sighting.left_m),
                right_end=pose.to_world(sighting.distance_m, sighting.right_m),
                visible_beyond_m=sighting.visible_beyond_m,
            )
            return
        if self._memory is None:
            return
        ahead = self._ahead(pose)
        if (
            ahead is not None
            and ahead >= self._memory.visible_beyond_m + self._cfg.visible_margin_m
        ):
            # 보여야 할 거리인데 안 보인다 → 치워졌거나 움직이는 것이었다.
            self._memory = None

    def distance_ahead(self, pose: Pose) -> float | None:
        """기억한 장애물이 차가 지나갈 길 위에 있으면 그 앞 거리(m). 없으면 None."""
        if self._memory is None:
            return None
        if self._is_far(pose):
            self._memory = None
            return None
        ahead = self._ahead(pose)
        if ahead is None:
            return None
        if ahead < -self._cfg.pass_margin_m:
            self._memory = None  # 다 지나갔다
            return None
        return max(ahead, 0.0)

    def _ahead(self, pose: Pose) -> float | None:
        """기억한 선분 중 차가 지나갈 길(좌우 ±폭) 안에 든 부분의 가장 가까운 앞 거리."""
        assert self._memory is not None
        f1, y1 = pose.to_car(*self._memory.left_end)
        f2, y2 = pose.to_car(*self._memory.right_end)
        span = _clip_to_band(y1, y2, self._cfg.path_half_width_m)
        if span is None:
            return None
        lo, hi = span
        return min(f1 + (f2 - f1) * lo, f1 + (f2 - f1) * hi)

    def _is_far(self, pose: Pose) -> bool:
        assert self._memory is not None
        f1, y1 = pose.to_car(*self._memory.left_end)
        f2, y2 = pose.to_car(*self._memory.right_end)
        nearest = _distance_to_segment((f1, y1), (f2, y2))
        return nearest > self._cfg.forget_distance_m


def _clip_to_band(y1: float, y2: float, half: float) -> tuple[float, float] | None:
    """선분(0→1) 중 좌우 위치가 -half~half 안인 부분의 시작·끝 비율. 없으면 None."""
    dy = y2 - y1
    if dy == 0:
        return (0.0, 1.0) if abs(y1) <= half else None
    t_a, t_b = (-half - y1) / dy, (half - y1) / dy
    lo, hi = max(0.0, min(t_a, t_b)), min(1.0, max(t_a, t_b))
    return (lo, hi) if lo <= hi else None


def _distance_to_segment(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    """차(원점)에서 선분까지의 가장 가까운 거리."""
    (x1, y1), (x2, y2) = p1, p2
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / length_sq))
    return math.hypot(x1 + dx * t, y1 + dy * t)
