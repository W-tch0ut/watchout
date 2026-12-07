"""물건 앞에 가기(#117)에 쓸 물건 위치를 /odom으로 기억한다 (#169).

물건은 팔 손목 카메라로 찾는다(가져오기 1단계). 다가가는 동안 차 노드가 물건을 다시 찾으려면
Hailo 칩을 찾기 도구와 같이 써야 해서 부딪힌다. 그래서 찾은 순간의 위치를 바닥 좌표로 바꿔
기억하고, 차가 움직인 만큼(/odom: 바퀴 + 자이로, 2026-12-04 실측으로 믿을 만함) 거꾸로 옮겨
"지금 차에서 본 물건 위치"를 만든다. 차 노드는 이것을 ObjectApproach에 카메라 대신 넣는다.

모터·카메라·ROS에 접근하지 않는다. 좌표: 차 중심 기준 x 앞 +, y 왼쪽 + (미터), 회전 왼쪽 +.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from car.object_approach import ObjectSighting

# 찾기 도구가 보는 바닥은 약 2m까지 (#136). 이보다 먼 값은 잘못 온 것으로 본다.
MAX_GOAL_DISTANCE_M = 2.5
# 이보다 오래된 /odom은 쓰지 않는다 (68Hz로 오므로 넉넉하다). 끊기면 "안 보인다" → 멈춤.
DEFAULT_ODOM_MAX_AGE_S = 0.3


@dataclass(frozen=True)
class OdomPose:
    """/odom이 알려 준 차 위치. 차를 켠 자리가 0."""

    x_m: float
    y_m: float
    yaw_rad: float
    stamp: float


def yaw_from_quaternion(x: float, y: float, z: float, w: float) -> float:
    """ROS 쿼터니언 → 바닥 위 방향(라디안, 왼쪽 +)."""
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def parse_object_goal(args: dict) -> tuple[float, float] | None:
    """명령의 x_cm·y_cm(차 중심 기준 물건 위치) → 미터. 없거나 틀리면 None.

    받는 쪽은 틀린 메시지를 무시한다 (CLAUDE.md 명령 메시지 형식).
    """
    x_cm, y_cm = args.get("x_cm"), args.get("y_cm")
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (x_cm, y_cm)):
        return None
    x_m, y_m = float(x_cm) / 100.0, float(y_cm) / 100.0
    if not (math.isfinite(x_m) and math.isfinite(y_m)):
        return None
    if math.hypot(x_m, y_m) > MAX_GOAL_DISTANCE_M:
        return None
    return x_m, y_m


class RememberedObject:
    """찾은 순간의 물건 위치를 바닥 좌표로 기억하고, 지금 차에서 본 위치로 돌려준다."""

    def __init__(self, x_m: float, y_m: float, seen_from: OdomPose) -> None:
        cos, sin = math.cos(seen_from.yaw_rad), math.sin(seen_from.yaw_rad)
        self._world_x = seen_from.x_m + cos * x_m - sin * y_m
        self._world_y = seen_from.y_m + sin * x_m + cos * y_m

    def sighting(
        self, pose: OdomPose | None, now: float, max_age_s: float = DEFAULT_ODOM_MAX_AGE_S
    ) -> ObjectSighting | None:
        """지금 차 기준 물건 위치. /odom이 없거나 오래됐으면 None (ObjectApproach가 멈춘다)."""
        if pose is None or now - pose.stamp > max_age_s:
            return None
        dx, dy = self._world_x - pose.x_m, self._world_y - pose.y_m
        cos, sin = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
        return ObjectSighting(x_m=cos * dx + sin * dy, y_m=-sin * dx + cos * dy, stamp=pose.stamp)
