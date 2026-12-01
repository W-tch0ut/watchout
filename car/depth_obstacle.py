"""뎁스 카메라 거리 사진에서 장애물 거리를 계산한다.

하드웨어(ROS2, 카메라)에는 접근하지 않는다. 거리 사진(numpy 배열)만 받아 계산하므로
실제 차 없이 가짜 배열로 테스트할 수 있다. 차에서 카메라를 연결하는 부분은
car/depth_obstacle_node.py에 있다.

계산 방법
1. 거리 사진의 각 점을 3차원 위치(앞쪽 거리, 옆 위치, 바닥에서의 높이)로 바꾼다.
2. 바닥(너무 낮은 점)과 차보다 높은 곳(너무 높은 점)은 장애물에서 뺀다.
3. 옆 위치로 왼쪽 / 차가 지나갈 길(가운데) / 오른쪽을 나누고, 각각 가장 가까운 거리를 구한다.
4. 거리 값이 0인 점은 "모름"이다. 반짝이는 바닥, 너무 가까운 물체, 검은 물체가 여기에 해당한다.
   이 점들은 장애물에서 빼되, 차 가까운 영역에서 얼마나 많은지(unknown_ratio)를 따로 알려준다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from car.obstacle_sensor import ObstacleReading, ObstacleSensor, OverheadSighting

MM_PER_M = 1000.0

# 바닥에서 렌즈 중심까지 높이. 2026-11-27 줄자로 잰 값.
DEFAULT_CAMERA_HEIGHT_M = 0.093
# 2026-11-27 사진으로 보면 카메라는 거의 정면을 본다. 아래로 숙이면 +.
DEFAULT_CAMERA_PITCH_DEG = 0.0
# 이보다 낮은 점은 바닥으로 본다. 바닥 측정 오차(약 1~2cm)보다 크게 잡는다.
DEFAULT_MIN_OBSTACLE_HEIGHT_M = 0.03
# 이보다 높은 점은 차(로봇팔 포함)에 부딪히지 않는다고 본다(예: 식탁 윗판).
# 로봇팔은 달리는 동안 기본 자세에서 바닥부터 35cm(2026-12-01 H2 확인) + 여유 5cm (#104).
DEFAULT_MAX_OBSTACLE_HEIGHT_M = 0.40
# 이보다 높은 곳에 걸린 장애물은 "머리 위 장애물"로 따로 알린다 (#104).
# 멈춤 거리(40cm)에서 카메라가 볼 수 있는 가장 높은 곳(약 26cm)보다 조금 낮게 잡는다.
# 그보다 높은 것은 멈추기 전에 시야 위로 사라지므로 기억해 두어야 한다.
DEFAULT_OVERHEAD_MIN_HEIGHT_M = 0.25
# 이보다 먼 점은 주행 판단에 쓰지 않는다. 멀수록 카메라 오차가 커진다.
DEFAULT_MAX_RANGE_M = 2.0
# 차 폭의 절반 + 여유. 이 안쪽이 "차가 지나갈 길"이다.
# 차 폭 17.5cm(2026-11-30 실측) → 절반 8.75cm + 여유 약 11cm.
# 15cm(여유 6cm)일 때 0.3m/s로 꺾으며 가다가 옆 물병에 부딪혔다 (#97).
DEFAULT_PATH_HALF_WIDTH_M = 0.20
# 계산을 빠르게 하려고 가로·세로 몇 칸마다 한 점씩 볼지.
DEFAULT_PIXEL_STEP = 2
# 한 방향에 장애물 점이 이보다 적으면 잡음으로 보고 무시한다.
DEFAULT_MIN_POINTS = 20
# 가장 가까운 거리로 최솟값 대신 하위 몇 %를 쓴다. 튀는 점 몇 개에 속지 않으려고.
NEAREST_PERCENTILE = 5.0
# 머리 위 장애물의 좌우 폭은 가장 가까운 곳에서 이만큼 안쪽까지의 점으로 잰다(앞쪽 끝).
OVERHEAD_EDGE_DEPTH_M = 0.10
# 머리 위 장애물이 화면 끝에서 이만큼 안에 닿으면, 화면 밖으로 더 이어진다고 본다.
FOV_EDGE_MARGIN_M = 0.03
# "화면 밖으로 더 이어짐"을 나타내는 좌우 위치 (집 안에서 충분히 큰 값)
UNBOUNDED_SIDE_M = 5.0


@dataclass(frozen=True)
class CameraIntrinsics:
    """카메라 렌즈 값(ROS camera_info의 K 행렬)."""

    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float


@dataclass(frozen=True)
class DepthObstacleConfig:
    camera_height_m: float = DEFAULT_CAMERA_HEIGHT_M
    camera_pitch_deg: float = DEFAULT_CAMERA_PITCH_DEG
    min_obstacle_height_m: float = DEFAULT_MIN_OBSTACLE_HEIGHT_M
    max_obstacle_height_m: float = DEFAULT_MAX_OBSTACLE_HEIGHT_M
    max_range_m: float = DEFAULT_MAX_RANGE_M
    path_half_width_m: float = DEFAULT_PATH_HALF_WIDTH_M
    pixel_step: int = DEFAULT_PIXEL_STEP
    min_points: int = DEFAULT_MIN_POINTS
    overhead_min_height_m: float = DEFAULT_OVERHEAD_MIN_HEIGHT_M

    def __post_init__(self) -> None:
        if self.camera_height_m <= 0:
            raise ValueError("camera_height_m must be positive")
        if not 0 <= self.min_obstacle_height_m < self.max_obstacle_height_m:
            raise ValueError("need 0 <= min_obstacle_height_m < max_obstacle_height_m")
        if not self.camera_height_m < self.overhead_min_height_m < self.max_obstacle_height_m:
            raise ValueError("need camera_height_m < overhead_min_height_m < max_obstacle_height_m")
        if self.max_range_m <= 0 or self.path_half_width_m <= 0:
            raise ValueError("max_range_m and path_half_width_m must be positive")
        if self.pixel_step < 1 or self.min_points < 1:
            raise ValueError("pixel_step and min_points must be at least 1")


def depth_from_buffer(
    data: bytes, width: int, height: int, step: int, big_endian: bool = False
) -> np.ndarray:
    """카메라가 보낸 바이트(한 줄에 step 바이트, 점마다 2바이트 mm)를 (높이, 너비) 배열로 바꾼다."""
    dtype = np.dtype(np.uint16).newbyteorder(">" if big_endian else "<")
    if step < width * dtype.itemsize or len(data) < step * height:
        raise ValueError(
            f"depth buffer too small: {len(data)} bytes for {width}x{height}, step {step}"
        )
    rows = np.frombuffer(data, dtype=np.uint8, count=step * height).reshape(height, step)
    pixels = rows[:, : width * dtype.itemsize].copy().view(dtype)
    return pixels.astype(np.uint16)


def analyze_depth(
    depth_mm: np.ndarray,
    intrinsics: CameraIntrinsics,
    config: DepthObstacleConfig,
    stamp: float,
) -> ObstacleReading:
    """거리 사진(mm 단위, 0 = 모름) 한 장에서 왼쪽·가운데·오른쪽 장애물 거리를 구한다."""
    if depth_mm.ndim != 2:
        raise ValueError(f"depth image must be 2D, got shape {depth_mm.shape}")
    if depth_mm.shape != (intrinsics.height, intrinsics.width):
        raise ValueError(
            f"depth shape {depth_mm.shape} does not match camera "
            f"{intrinsics.height}x{intrinsics.width}"
        )

    step = config.pixel_step
    rows = np.arange(0, intrinsics.height, step, dtype=np.float32)
    cols = np.arange(0, intrinsics.width, step, dtype=np.float32)
    z = depth_mm[::step, ::step].astype(np.float32) / MM_PER_M
    valid = z > 0

    # 카메라 기준 위치: 오른쪽 +x, 아래 +y, 앞 +z
    x = (cols[np.newaxis, :] - intrinsics.cx) * z / intrinsics.fx
    y = (rows[:, np.newaxis] - intrinsics.cy) * z / intrinsics.fy

    # 카메라가 아래로 숙인 만큼 돌려서 바닥 기준으로 바꾼다.
    pitch = math.radians(config.camera_pitch_deg)
    forward = z * math.cos(pitch) - y * math.sin(pitch)
    down = y * math.cos(pitch) + z * math.sin(pitch)
    height = config.camera_height_m - down

    obstacle = (
        valid
        & (height >= config.min_obstacle_height_m)
        & (height <= config.max_obstacle_height_m)
        & (forward > 0)
        & (forward <= config.max_range_m)
    )

    half = config.path_half_width_m
    left = _nearest(forward[obstacle & (x < -half)], config.min_points)
    center = _nearest(forward[obstacle & (np.abs(x) <= half)], config.min_points)
    right = _nearest(forward[obstacle & (x > half)], config.min_points)
    overhead = _overhead_sighting(
        forward,
        x,
        height,
        obstacle & (height >= config.overhead_min_height_m),
        cols,
        intrinsics,
        config,
    )

    return ObstacleReading(
        stamp=stamp,
        left_m=left,
        center_m=center,
        right_m=right,
        unknown_ratio=_near_unknown_ratio(valid, rows, intrinsics.cy),
        overhead=overhead,
    )


def _overhead_sighting(
    forward: np.ndarray,
    x: np.ndarray,
    height: np.ndarray,
    overhead: np.ndarray,
    cols: np.ndarray,
    intrinsics: CameraIntrinsics,
    config: DepthObstacleConfig,
) -> OverheadSighting | None:
    """길 위쪽에 걸린 장애물의 앞쪽 끝: 거리, 좌우 폭, 어디까지 다가가면 안 보이게 되는지."""
    half = config.path_half_width_m
    distance = _nearest(forward[overhead & (np.abs(x) <= half)], config.min_points)
    if distance is None:
        return None
    edge = overhead & (forward <= distance + OVERHEAD_EDGE_DEPTH_M)
    x_min = float(x[edge].min())
    x_max = float(x[edge].max())
    # 그 거리에서 화면 왼쪽·오른쪽 끝의 좌우 위치 (카메라 기준 오른쪽 +)
    view_left = (float(cols[0]) - intrinsics.cx) * distance / intrinsics.fx
    view_right = (float(cols[-1]) - intrinsics.cx) * distance / intrinsics.fx
    # ROS 규칙(왼쪽 +)으로 바꾼다. 화면 끝에 닿았으면 더 이어진다고 본다.
    left = UNBOUNDED_SIDE_M if x_min <= view_left + FOV_EDGE_MARGIN_M else -x_min
    right = -UNBOUNDED_SIDE_M if x_max >= view_right - FOV_EDGE_MARGIN_M else -x_max
    return OverheadSighting(
        distance_m=distance,
        left_m=left,
        right_m=right,
        visible_beyond_m=_visible_beyond(float(height[edge].min()), intrinsics, config),
    )


def _visible_beyond(
    bottom_m: float, intrinsics: CameraIntrinsics, config: DepthObstacleConfig
) -> float:
    """바닥에서 bottom_m 높이인 것이 화면 위쪽 끝에 걸리는 거리. 더 가까우면 안 보인다."""
    up = math.atan(intrinsics.cy / intrinsics.fy) - math.radians(config.camera_pitch_deg)
    if up <= 0:
        return math.inf
    return max(0.0, (bottom_m - config.camera_height_m) / math.tan(up))


def _nearest(distances: np.ndarray, min_points: int) -> float | None:
    if distances.size < min_points:
        return None
    return float(np.percentile(distances, NEAREST_PERCENTILE))


def _near_unknown_ratio(valid: np.ndarray, rows: np.ndarray, cy: float) -> float:
    """화면 아래쪽 절반(차 가까운 바닥과 물체가 보이는 곳)에서 거리를 못 잰 비율."""
    near = valid[rows >= cy]
    if near.size == 0:
        return 1.0
    return float(1.0 - near.mean())


class DepthObstacleSensor(ObstacleSensor):
    """뎁스 카메라로 만든 장애물 센서."""

    def __init__(self, config: DepthObstacleConfig | None = None) -> None:
        self._config = config or DepthObstacleConfig()
        self._intrinsics: CameraIntrinsics | None = None
        self._latest: ObstacleReading | None = None

    @property
    def has_intrinsics(self) -> bool:
        return self._intrinsics is not None

    def set_intrinsics(self, intrinsics: CameraIntrinsics) -> None:
        self._intrinsics = intrinsics

    def update(self, depth_mm: np.ndarray, stamp: float) -> ObstacleReading:
        """새 거리 사진을 받아 계산하고, 그 결과를 latest()로도 돌려준다."""
        if self._intrinsics is None:
            raise RuntimeError("camera intrinsics must be set before update()")
        self._latest = analyze_depth(depth_mm, self._intrinsics, self._config, stamp)
        return self._latest

    def latest(self) -> ObstacleReading | None:
        return self._latest
