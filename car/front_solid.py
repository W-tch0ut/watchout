"""이리 와: 앞을 막은 것이 사람인지, 그 뒤에 무언가 더 보이는지 (2026-12-10).

2026-12-10 실물: 다른 물건 바로 뒤에 앉은 주인에게 가다가, 물건 앞 0.5m에서 주인이 손목 화면에
크게 보여 물건을 주인으로 착각하고 "도착"했다. 사람이 크게 보이는지만으로는 둘을 가를 수 없다.

그래서 차 깊이 카메라(바닥 9cm)로 길 가운데의 장애물 점(높이 3cm~max_height_m)을 거리로 나눠 본다.
- near: 가장 가까운 장애물 거리부터 near_band_m 안의 점
- behind: 그보다 gap_m 뒤부터 behind_depth_m 안의 점
사람이 앞을 막았으면(다리·정강이) 점이 앞쪽에 몰린다. 다리가 가는 물건이면 그 사이로
뒤의 사람 다리가 보여 뒤 점이 많다. solid_ratio = near / (near + behind).
사람이 앞에 섰을 때도 바로 뒤 벽이 가까우면 뒤 점이 생긴다. 기준값은 실물 기록으로 맞춘다.

계산은 depth_obstacle.analyze_depth와 같은 방식(카메라 숙임만큼 돌려 바닥 기준 높이)이다.
그 파일은 차에서 다른 정리가 진행 중이라 건드리지 않고 여기서 따로 계산한다.
하드웨어에 접근하지 않아 가짜 거리 사진으로 테스트한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from car.depth_obstacle import (
    DEFAULT_MIN_OBSTACLE_HEIGHT_M,
    DEFAULT_PATH_HALF_WIDTH_M,
    MM_PER_M,
    CameraIntrinsics,
)

DEFAULT_NEAR_BAND_M = 0.10
DEFAULT_GAP_M = 0.15
DEFAULT_BEHIND_DEPTH_M = 0.80
DEFAULT_PIXEL_STEP = 2
# 점이 이보다 적으면 판단하지 않는다 (ratio None)
DEFAULT_MIN_POINTS = 20
# 앞을 막은 점들의 "꼭대기"는 이 백분위 높이 (튀는 점 몇 개는 무시)
TOP_PERCENTILE = 95.0
# 막는 폭: 길을 이 폭의 칸으로 나눠, 점이 WIDTH_MIN_POINTS개 이상인 칸만 막힌 것으로 센다
WIDTH_BIN_M = 0.02
WIDTH_MIN_POINTS = 3


@dataclass(frozen=True)
class FrontSolid:
    near: int
    """가장 가까운 장애물 근처의 점 수."""
    behind: int
    """그보다 뒤에 보이는 점 수."""
    min_points: int = DEFAULT_MIN_POINTS
    top_m: float | None = None
    width_m: float | None = None
    """앞을 막은 점들이 길을 가로로 막는 폭 (2cm 칸 중 막힌 칸 × 2cm). 점이 없으면 None.
    소파에 앉은 사람(발·정강이·소파 앞면)과 가는 물건 다리를 가르려고 잰다 (2026-12-11)."""
    """앞을 막은 점들의 꼭대기 높이 (바닥 기준, 위 5%는 무시). 점이 없으면 None.
    2026-12-11 실물: 바닥의 줄자(약 5cm)는 뒤가 비어 비율이 1.0이라 사람 다리와 구별이 안 됐다."""

    @property
    def ratio(self) -> float | None:
        """앞쪽에 몰린 비율 (0~1). 점이 너무 적으면 None."""
        total = self.near + self.behind
        return None if total < self.min_points else self.near / total


def front_solid(
    depth_mm: np.ndarray,
    intrinsics: CameraIntrinsics,
    distance_m: float,
    *,
    camera_height_m: float,
    camera_pitch_deg: float,
    max_height_m: float,
    min_height_m: float = DEFAULT_MIN_OBSTACLE_HEIGHT_M,
    path_half_width_m: float = DEFAULT_PATH_HALF_WIDTH_M,
    near_band_m: float = DEFAULT_NEAR_BAND_M,
    gap_m: float = DEFAULT_GAP_M,
    behind_depth_m: float = DEFAULT_BEHIND_DEPTH_M,
    pixel_step: int = DEFAULT_PIXEL_STEP,
) -> FrontSolid:
    """길 가운데에서 distance_m(가장 가까운 장애물) 근처 점과 그 뒤 점을 센다."""
    if depth_mm.shape != (intrinsics.height, intrinsics.width):
        raise ValueError(
            f"depth shape {depth_mm.shape} does not match camera "
            f"{intrinsics.height}x{intrinsics.width}"
        )
    rows = np.arange(0, intrinsics.height, pixel_step, dtype=np.float32)
    cols = np.arange(0, intrinsics.width, pixel_step, dtype=np.float32)
    z = depth_mm[::pixel_step, ::pixel_step].astype(np.float32) / MM_PER_M
    x = (cols[np.newaxis, :] - intrinsics.cx) * z / intrinsics.fx
    y = (rows[:, np.newaxis] - intrinsics.cy) * z / intrinsics.fy
    pitch = math.radians(camera_pitch_deg)
    forward = z * math.cos(pitch) - y * math.sin(pitch)
    height = camera_height_m - (y * math.cos(pitch) + z * math.sin(pitch))
    path = (
        (z > 0)
        & (height >= min_height_m)
        & (height <= max_height_m)
        & (np.abs(x) <= path_half_width_m)
    )
    ahead = forward[path]
    near = (ahead >= distance_m - near_band_m) & (ahead <= distance_m + near_band_m)
    back_from = distance_m + gap_m
    behind = (ahead >= back_from) & (ahead <= back_from + behind_depth_m)
    near_heights = height[path][near]
    if not near_heights.size:
        return FrontSolid(int(near.sum()), int(behind.sum()))
    top = float(np.percentile(near_heights, TOP_PERCENTILE))
    return FrontSolid(
        int(near.sum()),
        int(behind.sum()),
        top_m=top,
        width_m=_blocked_width(x[path][near], path_half_width_m),
    )


def _blocked_width(near_x: np.ndarray, path_half_width_m: float) -> float:
    """앞을 막은 점들의 가로 위치로, 길을 막은 폭(m)."""
    bins = int(math.ceil(2 * path_half_width_m / WIDTH_BIN_M))
    index = np.clip(((near_x + path_half_width_m) / WIDTH_BIN_M).astype(int), 0, bins - 1)
    counts = np.bincount(index, minlength=bins)
    return float(np.count_nonzero(counts >= WIDTH_MIN_POINTS) * WIDTH_BIN_M)
