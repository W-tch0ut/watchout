"""home_marker 테스트. OpenCV 없이, solvePnP가 냈을 법한 회전·위치 값을 직접 만들어 확인한다."""

import math

import numpy as np
import pytest

from car.depth_obstacle import CameraIntrinsics
from car.home_marker import MarkerLookStats, marker_corners_3d, sighting_from_camera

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


# ---------- 못 찾은 까닭 (MarkerLookStats) ----------


@pytest.mark.parametrize(
    ("stats", "expected"),
    [
        (MarkerLookStats(), "컬러 카메라 사진이 안 와요"),
        (MarkerLookStats(no_info=12), "컬러 카메라 정보(camera_info)가 안 와요"),
        (
            MarkerLookStats(errors=5, last_error="unsupported color encoding: yuv422"),
            "카메라 사진을 못 읽어요: unsupported color encoding: yuv422",
        ),
        (MarkerLookStats(frames=40, mirrored=3), "카메라 사진 좌우가 뒤집혀 있어요"),
        (MarkerLookStats(frames=40, other_ids={7, 3}), "다른 마커(id 3, 7)만 보였어요"),
        (MarkerLookStats(frames=40, found=2), "사진 40장 중 2장에서만 마커를 봤어요"),
        (MarkerLookStats(frames=40), "사진 40장에서 마커가 안 보였어요"),
    ],
)
def test_look_stats_summary(stats, expected):
    assert stats.summary() == expected


def test_look_stats_reset():
    stats = MarkerLookStats(frames=3, errors=1, other_ids={2})
    stats.reset()
    assert stats == MarkerLookStats()


# ---------- 실제 OpenCV로 (PC에 opencv가 있을 때만) ----------


def _marker_frame(mirror: bool) -> np.ndarray:
    cv2 = pytest.importorskip("cv2")
    if not hasattr(cv2, "aruco"):
        pytest.skip("no aruco")
    from car.home_marker import MARKER_DICT

    aruco = cv2.aruco
    if hasattr(aruco, "generateImageMarker"):
        marker = aruco.generateImageMarker(aruco.getPredefinedDictionary(aruco.DICT_4X4_50), 0, 200)
    else:
        marker = aruco.drawMarker(aruco.Dictionary_get(getattr(aruco, MARKER_DICT)), 0, 200)
    gray = np.full((480, 640), 255, dtype=np.uint8)
    gray[140:340, 220:420] = marker
    if mirror:
        gray = cv2.flip(gray, 1)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


INTRINSICS = CameraIntrinsics(width=640, height=480, fx=500.0, fy=500.0, cx=320.0, cy=240.0)


def test_detector_finds_marker_in_plain_frame():
    from car.home_marker import MarkerDetector

    frame = _marker_frame(mirror=False)
    detector = MarkerDetector(lens_x_m=LENS_X, camera_pitch_deg=0.0)
    sighting = detector.detect(frame, INTRINSICS, 1.0)
    assert sighting is not None and sighting.x_m > LENS_X
    assert detector.seen_ids == (0,) and not detector.seen_mirrored


def test_detector_reports_mirrored_frame():
    from car.home_marker import MarkerDetector

    frame = _marker_frame(mirror=True)
    detector = MarkerDetector(lens_x_m=LENS_X, camera_pitch_deg=0.0)
    assert detector.detect(frame, INTRINSICS, 1.0) is None
    assert detector.seen_mirrored
