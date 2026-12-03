"""floor_map 테스트 (#136). 실제 사진 대신, 계산으로 만든 가짜 핀홀 카메라로 바닥 점을 찍는다."""

import math

import numpy as np
import pytest

from car.floor_map import (
    FloorMaps,
    FloorPoint,
    fit_floor_map,
    floor_contact,
    pixel_to_floor,
    rotate_about_axis,
)

# 가짜 손목 카메라: 바닥에서 0.48m, 팔 축보다 0.20m 앞, 왼쪽 0.07m, 30° 숙이고 조금(5°) 오른쪽을 봄
CAM = np.array([0.17, 0.07, 0.48])
PITCH = math.radians(30)
YAW = math.radians(-5)
F, CX, CY = 500.0, 320.0, 240.0


def project(x, y):
    """바닥 (x, y, 0) → 화면 (u, v). 카메라 앞쪽이 +x, 화면 오른쪽이 차의 오른쪽(-y)."""
    d = np.array([x, y, 0.0]) - CAM
    # 차 좌표 → 카메라 좌표 (yaw, pitch 순서로 돌림)
    cy, sy = math.cos(-YAW), math.sin(-YAW)
    d = np.array([cy * d[0] - sy * d[1], sy * d[0] + cy * d[1], d[2]])
    cp, sp = math.cos(PITCH), math.sin(PITCH)
    forward = cp * d[0] - sp * d[2]
    down = sp * d[0] + cp * d[2]
    right = -d[1]
    return CX + F * right / forward, CY - F * down / forward


def calib_points(points):
    return [FloorPoint(*project(x, y), x, y) for x, y in points]


GRID = [(0.5, 0.0), (0.8, 0.2), (1.2, -0.2), (0.6, -0.25), (1.0, 0.3), (1.5, 0.0)]


def test_fit_recovers_floor_positions():
    h = fit_floor_map(calib_points(GRID))

    for x, y in [(0.7, 0.1), (1.3, -0.15), (0.9, 0.0)]:
        got = pixel_to_floor(h, *project(x, y))
        assert got == pytest.approx((x, y), abs=1e-6)


def test_four_points_are_enough():
    h = fit_floor_map(calib_points(GRID[:4]))
    assert pixel_to_floor(h, *project(1.0, 0.1)) == pytest.approx((1.0, 0.1), abs=1e-6)


def test_needs_four_points_not_on_a_line():
    with pytest.raises(ValueError, match="at least"):
        fit_floor_map(calib_points(GRID[:3]))
    with pytest.raises(ValueError, match="degenerate"):
        fit_floor_map(calib_points([(0.5, 0.0), (0.8, 0.0), (1.1, 0.0), (1.4, 0.0)]))


def test_above_horizon_is_none():
    h = fit_floor_map(calib_points(GRID))
    # 화면 맨 위보다 훨씬 위 (지평선 너머)
    assert pixel_to_floor(h, 320.0, -2000.0) is None


def test_rotate_about_axis_left_is_positive():
    x, y = rotate_about_axis(1.03, 0.0, 90.0, axis_x_m=0.03)
    assert (x, y) == pytest.approx((0.03, 1.0))
    assert rotate_about_axis(0.5, 0.1, 0.0) == pytest.approx((0.5, 0.1))


def test_floor_contact_is_bottom_center():
    assert floor_contact((100, 50, 140, 90)) == (120, 90)


def test_locate_uses_tilt_and_pan():
    h = fit_floor_map(calib_points(GRID))
    maps = FloorMaps(by_tilt={-30.0: h}, axis_x_m=-0.03)
    u, v = project(1.0, 0.0)
    box = (u - 20, v - 30, u + 20, v)  # 아래쪽 가운데가 (u, v)

    assert maps.locate(box, pan_deg=0, tilt_deg=-30) == pytest.approx((1.0, 0.0), abs=1e-6)
    left = maps.locate(box, pan_deg=60, tilt_deg=-30)
    assert left == pytest.approx(rotate_about_axis(1.0, 0.0, 60, -0.03), abs=1e-6)
    assert left[1] > 0  # 받침을 왼쪽으로 돌렸으면 물건도 왼쪽
    assert maps.locate(box, pan_deg=0, tilt_deg=-15) is None  # 보정 없는 각도


def test_save_and_load(tmp_path):
    maps = FloorMaps(by_tilt={-30.0: fit_floor_map(calib_points(GRID))})
    path = tmp_path / "floor_map.json"

    maps.save(path)
    loaded = FloorMaps.load(path)

    assert loaded.axis_x_m == maps.axis_x_m
    np.testing.assert_allclose(loaded.by_tilt[-30.0], maps.by_tilt[-30.0])


def test_load_rejects_bad_shape(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"by_tilt": {"-30": [[1, 0], [0, 1]]}}', encoding="utf-8")
    with pytest.raises(ValueError):
        FloorMaps.load(path)
