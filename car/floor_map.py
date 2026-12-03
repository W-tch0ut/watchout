"""손목 카메라 화면 위치 → 차 기준 바닥 위치 (#136, 가져오기 1단계 → 2단계).

물건 찾기(object_search)가 찾은 화면 위치를 "차 중심에서 앞 몇 m, 왼쪽 몇 m"로 바꿔
2단계(#117 물건 앞에 가기)에 넘긴다.

방법: 바닥은 평평하다고 보고, 화면 → 바닥을 "바닥 사영 변환(호모그래피, 3×3 행렬)" 하나로 바꾼다.
카메라 렌즈가 핀홀이면 바닥 위의 점은 이 행렬 하나로 정확히 옮겨진다.
- 팔 받침 0°에서 손목 각도(가까운 곳·먼 곳)마다 행렬을 하나씩 보정한다. 리모컨을 자로 잰 자리
  4곳 이상에 놓고 화면 위치를 기록하면 된다 (fit_floor_map).
- 받침을 돌리면 카메라가 받침 축을 중심으로 그대로 돈다 → 받침 0°에서 구한 위치를 받침 축을
  중심으로 그만큼 돌리면 된다. 그래서 받침 각도마다 보정할 필요가 없다.
- 카메라가 꺾인 받침에 달린 것(옆으로 7cm, 비스듬히 봄)도 이 행렬에 저절로 들어간다.

물건의 바닥 위치로는 상자 아래쪽 가운데를 쓴다 (물건이 바닥에 닿는 곳).
렌즈 왜곡은 고치지 않는다 (가장자리에서 몇 cm 틀릴 수 있다 → 2단계가 다시 재며 다가간다).

좌표: 차 중심 기준, x 앞 +, y 왼쪽 + (미터). 받침 각도 왼쪽 +.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# 팔 받침이 도는 축의 위치 (차 중심 기준 앞쪽 m).
# 성완님 arm/config.py ARM_OFFSET_X (2026-11-30 실측, 뒤 3cm).
# 2026-12-03 보정은 받침 0°에서만 했다. 받침을 돌린 자리에서의 오차는 아직 재지 않았다.
DEFAULT_ARM_AXIS_X_M = -0.03
MIN_POINTS = 4


@dataclass(frozen=True)
class FloorPoint:
    """보정에 쓰는 한 점: 화면 위치(픽셀)와 그 물건이 놓인 바닥 위치(차 기준, 받침 0°일 때)."""

    u: float
    v: float
    x_m: float
    y_m: float


def fit_floor_map(points: Sequence[FloorPoint]) -> np.ndarray:
    """화면(u, v) → 바닥(x, y) 사영 변환 3×3을 구한다 (4점 이상, 직접 선형 변환 + 최소제곱).

    점이 모자라거나 한 줄 위에 있어서 풀 수 없으면 ValueError.
    """
    if len(points) < MIN_POINTS:
        raise ValueError(f"need at least {MIN_POINTS} points, got {len(points)}")
    rows = []
    for p in points:
        rows.append([p.u, p.v, 1, 0, 0, 0, -p.x_m * p.u, -p.x_m * p.v, -p.x_m])
        rows.append([0, 0, 0, p.u, p.v, 1, -p.y_m * p.u, -p.y_m * p.v, -p.y_m])
    a = np.asarray(rows, dtype=float)
    _, s, vt = np.linalg.svd(a)
    # 9개 미지수 중 8개가 정해져야(계수 8) 답이 하나다. 점들이 한 줄 위에 있으면 계수가 모자란다
    if s[7] < 1e-9 * s[0]:
        raise ValueError("points are degenerate (on a line?)")
    h = vt[-1].reshape(3, 3)
    if abs(h[2, 2]) < 1e-12:
        raise ValueError("cannot normalize floor map")
    return h / h[2, 2]


def pixel_to_floor(h: np.ndarray, u: float, v: float) -> tuple[float, float] | None:
    """화면 (u, v) → 바닥 (x, y). 지평선 위(바닥이 아닌 곳)라 못 옮기면 None."""
    x, y, w = np.asarray(h, dtype=float) @ np.array([u, v, 1.0])
    if w <= 1e-9:
        return None
    return float(x / w), float(y / w)


def rotate_about_axis(
    x_m: float, y_m: float, pan_deg: float, axis_x_m: float = DEFAULT_ARM_AXIS_X_M
) -> tuple[float, float]:
    """받침 0°에서 구한 바닥 위치를, 받침을 pan_deg 돌렸을 때의 위치로 (받침 축 중심, 왼쪽 +)."""
    a = math.radians(pan_deg)
    dx = x_m - axis_x_m
    return axis_x_m + dx * math.cos(a) - y_m * math.sin(a), dx * math.sin(a) + y_m * math.cos(a)


def floor_contact(box: tuple[float, float, float, float]) -> tuple[float, float]:
    """상자에서 물건이 바닥에 닿는 곳: 아래쪽 가운데 (u, v)."""
    x0, _, x1, y1 = box
    return (x0 + x1) / 2, y1


@dataclass
class FloorMaps:
    """손목 각도(숙인 각도, 도)마다 받침 0°에서 보정한 사영 변환."""

    by_tilt: dict[float, np.ndarray]
    axis_x_m: float = DEFAULT_ARM_AXIS_X_M

    def locate(
        self, box: tuple[float, float, float, float], pan_deg: float, tilt_deg: float
    ) -> tuple[float, float] | None:
        """화면 속 물건 상자 → 차 기준 바닥 위치. 이 각도의 보정이 없거나 지평선 위면 None."""
        h = self.by_tilt.get(float(tilt_deg))
        if h is None:
            return None
        point = pixel_to_floor(h, *floor_contact(box))
        if point is None:
            return None
        return rotate_about_axis(*point, pan_deg, self.axis_x_m)

    def save(self, path: Path) -> None:
        data = {
            "axis_x_m": self.axis_x_m,
            "by_tilt": {str(t): np.asarray(h).tolist() for t, h in self.by_tilt.items()},
        }
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> FloorMaps:
        data = json.loads(path.read_text(encoding="utf-8"))
        by_tilt = {float(t): np.asarray(h, dtype=float) for t, h in data["by_tilt"].items()}
        for h in by_tilt.values():
            if h.shape != (3, 3):
                raise ValueError("each floor map must be 3x3")
        return cls(by_tilt=by_tilt, axis_x_m=float(data.get("axis_x_m", DEFAULT_ARM_AXIS_X_M)))
