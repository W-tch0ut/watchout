"""depth_obstacle 테스트.

실제 거리 사진 대신, 바닥과 상자를 계산으로 그린 작은 가짜 거리 사진을 쓴다.
"""

import math

import numpy as np
import pytest

from car.depth_obstacle import (
    CameraIntrinsics,
    DepthObstacleConfig,
    DepthObstacleSensor,
    analyze_depth,
    depth_from_buffer,
)
from car.obstacle_sensor import ObstacleReading

# 작은 가짜 카메라. cy를 x.5로 두어 지평선이 정확히 한 줄에 걸리지 않게 한다.
CAM = CameraIntrinsics(width=64, height=48, fx=50.0, fy=50.0, cx=31.5, cy=23.5)
HEIGHT_M = 0.10
CONFIG = DepthObstacleConfig(camera_height_m=HEIGHT_M, pixel_step=1, min_points=3)


def floor(pitch_deg: float = 0.0) -> np.ndarray:
    """카메라가 HEIGHT_M 높이에서 pitch_deg만큼 숙였을 때 보이는 평평한 바닥(mm)."""
    pitch = math.radians(pitch_deg)
    depth = np.zeros((CAM.height, CAM.width), dtype=np.uint16)
    for v in range(CAM.height):
        dy = (v - CAM.cy) / CAM.fy
        down = dy * math.cos(pitch) + math.sin(pitch)
        if down > 0:
            depth[v, :] = round(HEIGHT_M / down * 1000)
    return depth


def add_box(
    depth: np.ndarray,
    distance_m: float,
    center_x_m: float,
    half_width_m: float,
    bottom_m: float = 0.0,
    top_m: float = 0.30,
) -> np.ndarray:
    """카메라가 정면을 볼 때, distance_m 앞에 선 상자(세워진 판)를 그린다."""
    out = depth.copy()
    u0 = round(CAM.cx + (center_x_m - half_width_m) * CAM.fx / distance_m)
    u1 = round(CAM.cx + (center_x_m + half_width_m) * CAM.fx / distance_m)
    v_top = round(CAM.cy + (HEIGHT_M - top_m) * CAM.fy / distance_m)
    v_bottom = round(CAM.cy + (HEIGHT_M - bottom_m) * CAM.fy / distance_m)
    out[max(v_top, 0) : max(v_bottom, 0) + 1, max(u0, 0) : max(u1, 0) + 1] = round(
        distance_m * 1000
    )
    return out


def test_flat_floor_is_not_an_obstacle():
    reading = analyze_depth(floor(), CAM, CONFIG, stamp=1.0)

    assert reading.left_m is None
    assert reading.center_m is None
    assert reading.right_m is None
    assert reading.unknown_ratio == 0.0
    assert reading.stamp == 1.0


def test_box_in_front_is_reported_in_center():
    depth = add_box(floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.08)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m == pytest.approx(1.0, abs=0.01)
    assert reading.left_m is None
    assert reading.right_m is None


def test_box_on_the_left_is_reported_on_left_only():
    depth = add_box(floor(), distance_m=0.8, center_x_m=-0.35, half_width_m=0.08)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.left_m == pytest.approx(0.8, abs=0.01)
    assert reading.center_m is None
    assert reading.right_m is None


def test_box_with_small_gap_beside_car_counts_as_center():
    # 차 오른쪽 끝(8.75cm)에서 약 7cm 떨어진 물건: 빠르게 꺾으면 부딪힌다 (#97)
    depth = add_box(floor(), distance_m=0.8, center_x_m=0.18, half_width_m=0.02)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m == pytest.approx(0.8, abs=0.01)


def test_nearest_of_two_boxes():
    depth = add_box(floor(), distance_m=1.5, center_x_m=0.0, half_width_m=0.1)
    depth = add_box(depth, distance_m=0.6, center_x_m=0.3, half_width_m=0.05)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m == pytest.approx(1.5, abs=0.01)
    assert reading.right_m == pytest.approx(0.6, abs=0.01)
    assert reading.nearest_m() == pytest.approx(0.6, abs=0.01)


def test_unknown_pixels_are_not_treated_as_free_or_obstacle():
    # 반짝이는 바닥처럼 화면 전체가 거리 0(모름)
    depth = np.zeros((CAM.height, CAM.width), dtype=np.uint16)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.nearest_m() is None
    assert reading.unknown_ratio == 1.0


def test_shiny_floor_with_box_still_finds_box_and_reports_unknown():
    blank = np.zeros((CAM.height, CAM.width), dtype=np.uint16)
    depth = add_box(blank, distance_m=1.0, center_x_m=0.0, half_width_m=0.08)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m == pytest.approx(1.0, abs=0.01)
    assert reading.unknown_ratio > 0.8


def test_box_beyond_max_range_is_ignored():
    depth = add_box(floor(), distance_m=3.0, center_x_m=0.0, half_width_m=0.3)

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m is None


def test_object_higher_than_car_is_ignored():
    # 식탁 윗판처럼 0.6~0.8m 높이에만 있는 물체
    depth = add_box(
        floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.2, bottom_m=0.6, top_m=0.8
    )

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m is None


def test_too_few_points_are_ignored_as_noise():
    depth = floor()
    depth[10, 30] = 900  # 튀는 점 하나
    config = DepthObstacleConfig(camera_height_m=HEIGHT_M, pixel_step=1, min_points=5)

    reading = analyze_depth(depth, CAM, config, stamp=0.0)

    assert reading.center_m is None


def test_tilted_camera_floor_is_not_an_obstacle_when_pitch_is_set():
    config = DepthObstacleConfig(camera_height_m=HEIGHT_M, camera_pitch_deg=10.0, pixel_step=1)

    reading = analyze_depth(floor(pitch_deg=10.0), CAM, config, stamp=0.0)

    assert reading.nearest_m() is None


def test_wrong_shape_is_rejected():
    with pytest.raises(ValueError, match="does not match"):
        analyze_depth(np.zeros((10, 10), dtype=np.uint16), CAM, CONFIG, stamp=0.0)
    with pytest.raises(ValueError, match="2D"):
        analyze_depth(np.zeros((48, 64, 3), dtype=np.uint16), CAM, CONFIG, stamp=0.0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"camera_height_m": 0.0},
        {"min_obstacle_height_m": 0.5, "max_obstacle_height_m": 0.5},
        {"max_range_m": -1.0},
        {"pixel_step": 0},
        {"min_points": 0},
        {"overhead_min_height_m": 0.05},  # 카메라보다 낮음
        {"overhead_min_height_m": 0.45},  # 장애물 높이 상한보다 높음
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        DepthObstacleConfig(**kwargs)


def test_depth_from_buffer_handles_row_padding_and_byte_order():
    values = np.array([[1, 2, 3], [400, 500, 600]], dtype="<u2")
    padded = np.zeros((2, 4), dtype="<u2")  # 한 줄 끝에 빈 칸 하나(step = 8바이트)
    padded[:, :3] = values

    little = depth_from_buffer(padded.tobytes(), width=3, height=2, step=8)
    big = depth_from_buffer(
        padded.astype(">u2").tobytes(), width=3, height=2, step=8, big_endian=True
    )

    np.testing.assert_array_equal(little, values)
    np.testing.assert_array_equal(big, values)


def test_depth_from_buffer_rejects_short_data():
    with pytest.raises(ValueError, match="too small"):
        depth_from_buffer(b"\x00" * 10, width=3, height=2, step=6)


def test_sensor_needs_intrinsics_before_update():
    sensor = DepthObstacleSensor(CONFIG)

    assert sensor.latest() is None
    with pytest.raises(RuntimeError):
        sensor.update(floor(), stamp=0.0)


def test_sensor_keeps_latest_and_drops_stale_readings():
    sensor = DepthObstacleSensor(CONFIG)
    sensor.set_intrinsics(CAM)
    depth = add_box(floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.08)

    reading = sensor.update(depth, stamp=10.0)

    assert sensor.latest() is reading
    assert sensor.fresh(now=10.2, max_age_s=0.5) is reading
    # 카메라가 멈춰서 새 값이 안 오면 None → 주행 코드는 멈춘다
    assert sensor.fresh(now=11.0, max_age_s=0.5) is None


def test_reading_nearest_without_obstacles_is_none():
    reading = ObstacleReading(
        stamp=0.0, left_m=None, center_m=None, right_m=None, unknown_ratio=0.0
    )

    assert reading.nearest_m() is None


def test_shelf_at_arm_height_is_reported_as_overhead():
    # 바닥은 뚫리고 30~38cm 높이에 판이 걸린 선반 (#104)
    depth = add_box(
        floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.2, bottom_m=0.30, top_m=0.38
    )

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.overhead is not None
    assert reading.overhead.distance_m == pytest.approx(1.0, abs=0.01)
    assert reading.overhead.left_m == pytest.approx(0.2, abs=0.03)  # 왼쪽 +
    assert reading.overhead.right_m == pytest.approx(-0.2, abs=0.03)
    # 판 아래쪽(약 0.3m)이 화면 위쪽 끝에 걸리는 거리: (0.3 - 0.1) / (23.5 / 50)
    assert reading.overhead.visible_beyond_m == pytest.approx(0.2 / 0.47, abs=0.05)


def test_overhead_reaching_edge_of_view_is_treated_as_continuing():
    depth = add_box(
        floor(), distance_m=1.0, center_x_m=0.0, half_width_m=2.0, bottom_m=0.30, top_m=0.38
    )

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.overhead is not None
    assert reading.overhead.left_m > 1.0
    assert reading.overhead.right_m < -1.0


def test_low_box_is_not_overhead():
    depth = add_box(floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.08, top_m=0.20)

    assert analyze_depth(depth, CAM, CONFIG, stamp=0.0).overhead is None


def test_overhead_beside_path_is_not_reported():
    depth = add_box(
        floor(), distance_m=1.0, center_x_m=0.5, half_width_m=0.1, bottom_m=0.30, top_m=0.38
    )

    assert analyze_depth(depth, CAM, CONFIG, stamp=0.0).overhead is None


def test_things_above_arm_height_are_ignored():
    # 팔(35cm) + 여유 5cm보다 높으면 차와 팔이 밑으로 지나갈 수 있다 (#104)
    depth = add_box(
        floor(), distance_m=1.0, center_x_m=0.0, half_width_m=0.2, bottom_m=0.43, top_m=0.48
    )

    reading = analyze_depth(depth, CAM, CONFIG, stamp=0.0)

    assert reading.center_m is None
    assert reading.overhead is None
