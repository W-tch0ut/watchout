"""home_marker 테스트. OpenCV 없이, solvePnP가 냈을 법한 회전·위치 값을 직접 만들어 확인한다."""

import math

import numpy as np
import pytest

from car.home_marker import marker_corners_3d, sighting_from_camera

LENS_X = 0.10


def facing_rotation(into_wall_left_rad: float = 0.0) -> np.ndarray:
    """마커 회전 (마커 좌표축 → 광학 좌표). 집 안쪽 방향이 차 정면에서 왼쪽으로 몇 rad인지로 만든다.

    광학 좌표: x 오른쪽, y 아래, z 정면. 차 앞 = z, 차 왼쪽 = -x.
    """
    a = into_wall_left_rad
    into_wall = np.array([-math.sin(a), 0.0, math.cos(a)])  # 광학 좌표
    z_axis = -into_wall  # 마커 면에서 카메라 쪽으로 나오는 축
    y_axis = np.array([0.0, -1.0, 0.0])  # 마커 위쪽 = 광학 위(-y)
    x_axis = np.cross(y_axis, z_axis)
    return np.column_stack([x_axis, y_axis, z_axis])


def test_marker_straight_ahead():
    s = sighting_from_camera(
        facing_rotation(), np.array([0.0, 0.0, 1.0]), lens_x_m=LENS_X, camera_pitch_deg=0, stamp=3
    )
    assert s.x_m == pytest.approx(1.0 + LENS_X)
    assert s.y_m == pytest.approx(0.0)
    assert s.heading_rad == pytest.approx(0.0)
    assert s.stamp == 3


def test_marker_on_the_left_has_positive_y():
    s = sighting_from_camera(
        facing_rotation(), np.array([-0.2, 0.0, 1.0]), lens_x_m=LENS_X, camera_pitch_deg=0, stamp=0
    )
    assert s.y_m == pytest.approx(0.2)


@pytest.mark.parametrize("deg", [-40, -10, 25])
def test_house_axis_direction(deg):
    rotation = facing_rotation(math.radians(deg))
    s = sighting_from_camera(
        rotation, np.array([0.0, 0.0, 1.0]), lens_x_m=LENS_X, camera_pitch_deg=0, stamp=0
    )
    assert math.degrees(s.heading_rad) == pytest.approx(deg)


def test_pitch_down_shortens_forward():
    s = sighting_from_camera(
        facing_rotation(), np.array([0.0, 0.0, 1.0]), lens_x_m=0.0, camera_pitch_deg=10, stamp=0
    )
    assert s.x_m == pytest.approx(math.cos(math.radians(10)))


def test_corners_are_a_square_of_the_given_size():
    corners = marker_corners_3d(0.08)
    assert corners.shape == (4, 3)
    assert np.linalg.norm(corners[1] - corners[0]) == pytest.approx(0.08)
    assert corners[0][0] < 0 < corners[0][1]  # aruco 순서: 왼쪽 위부터
