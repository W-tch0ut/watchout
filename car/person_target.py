"""사람 상자와 거리 사진으로 "사람이 어느 방향, 몇 m에 있는지"를 만든다.

컬러 사진과 거리 사진은 같은 크기(640x480)이고 같은 곳을 본다고 가정한다
(HP60C는 두 사진의 시야각이 같다. 2026-11-30 50cm·1m 상자 사진에서 위치가 맞았다).
하드웨어에 접근하지 않아 가짜 배열로 테스트한다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from car.depth_obstacle import MM_PER_M, CameraIntrinsics
from car.person_detector import PersonBox

# 상자 가운데 이 비율만 본다. 상자 가장자리에는 사람 뒤 배경(벽 등)이 섞인다.
CENTER_WIDTH_RATIO = 0.5
# 남은 점 중 가까운 쪽 이 비율 값을 거리로 쓴다. 다리 사이로 보이는 먼 배경을 피하려고.
DISTANCE_PERCENTILE = 25.0
# 거리 값이 있는 점이 이보다 적으면 거리를 모른다고 본다.
MIN_VALID_POINTS = 30


@dataclass(frozen=True)
class PersonTarget:
    """다가갈 후보 한 명."""

    bearing_rad: float
    """정면 기준 방향. 오른쪽이 +."""
    distance_m: float | None
    """앞쪽 거리. 거리 사진에서 못 재면 None (너무 가깝거나 검은 옷 등)."""
    box: PersonBox
    stamp: float


def bearing_rad(box: PersonBox, intrinsics: CameraIntrinsics) -> float:
    return math.atan2(box.center_x - intrinsics.cx, intrinsics.fx)


def person_distance_m(depth_mm: np.ndarray, box: PersonBox) -> float | None:
    height, width = depth_mm.shape
    half = box.width * CENTER_WIDTH_RATIO / 2
    x0 = max(int(box.center_x - half), 0)
    x1 = min(int(math.ceil(box.center_x + half)), width)
    y0 = max(int(box.y0), 0)
    y1 = min(int(math.ceil(box.y1)), height)
    if x1 <= x0 or y1 <= y0:
        return None
    region = depth_mm[y0:y1, x0:x1]
    valid = region[region > 0]
    if valid.size < MIN_VALID_POINTS:
        return None
    return float(np.percentile(valid, DISTANCE_PERCENTILE)) / MM_PER_M


def make_targets(
    boxes: Sequence[PersonBox],
    depth_mm: np.ndarray,
    intrinsics: CameraIntrinsics,
    stamp: float,
) -> list[PersonTarget]:
    if depth_mm.shape != (intrinsics.height, intrinsics.width):
        raise ValueError(
            f"depth shape {depth_mm.shape} does not match camera "
            f"{intrinsics.height}x{intrinsics.width}"
        )
    return [
        PersonTarget(
            bearing_rad=bearing_rad(box, intrinsics),
            distance_m=person_distance_m(depth_mm, box),
            box=box,
            stamp=stamp,
        )
        for box in boxes
    ]
