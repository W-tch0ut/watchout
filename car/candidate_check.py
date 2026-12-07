"""찾기 후보를 가까이 가서 다시 보기 위한 계산 (#169, 가져오기 1단계 → 2단계 사이).

점수만으로는 진짜 물건과 착각을 못 가른다
(2026-12-04 실물: 1.5m 인형 0.28~0.45, 의자 위 털 재킷 0.54).
가까이서 보면 진짜는 점수가 오르고(리모컨 1m 0.44~0.81) 착각은 대개 떨어진다. 그래서
1. 한 바퀴 둘러보며 모은 후보(car/object_search.py collect_all)를 바닥 좌표(/odom)로 바꿔
2. 여러 방향에서 본 같은 물건은 하나로 합치고 (merge_candidates)
3. 점수 높은 것부터 look_from_m 앞까지 다가가서 (look_goal → 차 노드 approach target=object)
4. 팔 카메라로 다시 봐서 확실하면(is_verified) 그 물건으로 정한다.

모터·카메라·ROS에 접근하지 않는다. 좌표: 차 중심 기준 x 앞 +, y 왼쪽 + (미터), 바닥 좌표는 /odom.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from car.object_memory import OdomPose

# 이 거리 안의 후보는 같은 물건으로 본다 (팔 카메라 바닥 위치 오차 1~3cm + 차 회전 어림 오차)
DEFAULT_MERGE_RADIUS_M = 0.30
# 다시 볼 때 물건이 차 중심에서 이만큼 앞에 오게 선다. 손목 30° 숙임이 바닥 약 0.6~1.2m를 본다.
DEFAULT_LOOK_FROM_M = 0.85
# 가까이서 다시 볼 때 "진짜" 기준: 이 점수 이상이 이만큼
DEFAULT_VERIFY_MIN_SCORE = 0.5
DEFAULT_VERIFY_FRAMES = 3
# 후보를 이만큼까지만 가 본다 (착각이 많아도 끝나게)
DEFAULT_MAX_CHECKS = 3


@dataclass(frozen=True)
class FloorCandidate:
    """바닥 좌표(/odom)의 후보 하나."""

    x_m: float
    y_m: float
    score: float
    """본 것 중 가장 높은 점수."""
    views: int = 1
    """몇 곳에서 봤나 (합친 수)."""


def to_floor(x_m: float, y_m: float, pose: OdomPose) -> tuple[float, float]:
    """차 기준 위치 → 바닥 좌표."""
    cos, sin = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
    return pose.x_m + cos * x_m - sin * y_m, pose.y_m + sin * x_m + cos * y_m


def to_car(x_m: float, y_m: float, pose: OdomPose) -> tuple[float, float]:
    """바닥 좌표 → 지금 차 기준 위치."""
    dx, dy = x_m - pose.x_m, y_m - pose.y_m
    cos, sin = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
    return cos * dx + sin * dy, -sin * dx + cos * dy


def merge_candidates(
    candidates: list[FloorCandidate], radius_m: float = DEFAULT_MERGE_RADIUS_M
) -> list[FloorCandidate]:
    """가까운 후보끼리 합친다 (점수 높은 것의 위치를 쓴다). 점수 높은 순."""
    merged: list[FloorCandidate] = []
    for c in sorted(candidates, key=lambda c: c.score, reverse=True):
        for k, m in enumerate(merged):
            if math.hypot(c.x_m - m.x_m, c.y_m - m.y_m) <= radius_m:
                merged[k] = FloorCandidate(m.x_m, m.y_m, m.score, m.views + c.views)
                break
        else:
            merged.append(c)
    return merged


def look_goal(
    x_m: float, y_m: float, look_from_m: float, stop_x_m: float
) -> tuple[float, float] | None:
    """물건이 look_from_m 앞에 오게 서려면 차 노드에 보낼 '물건 위치'. 이미 가까우면 None.

    차 노드(approach target=object)는 물건이 차 중심 앞 stop_x_m에 오게 선다. 그래서 물건 쪽으로
    (look_from_m - stop_x_m)만큼 당긴 점을 보낸다. 진짜 물건은 그보다 멀어서 장애물로 보지 않는다.
    """
    distance = math.hypot(x_m, y_m)
    if distance <= look_from_m:
        return None
    scale = (distance - (look_from_m - stop_x_m)) / distance
    return x_m * scale, y_m * scale


def is_verified(
    scores: list[float],
    min_score: float = DEFAULT_VERIFY_MIN_SCORE,
    frames: int = DEFAULT_VERIFY_FRAMES,
) -> bool:
    """가까이서 다시 본 점수들로 진짜인지."""
    return sum(1 for s in scores if s >= min_score) >= frames
