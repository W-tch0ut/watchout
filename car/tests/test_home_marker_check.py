"""home_marker_check 테스트. ROS·카메라 없이 화면에 찍을 숫자만 확인한다."""

import math

import pytest

from car.home_marker import MarkerLookStats
from car.home_marker_check import PoseWindow, drive_line, frame_line, gyro_line, marker_line
from car.overhead_memory import Pose


def test_window_averages_recent_poses_and_spread():
    window = PoseWindow(window_s=1.0)
    for i, y in enumerate([0.02, 0.04, 0.02, 0.04]):
        window.add(10.0 + i * 0.1, Pose(0.5, y, math.pi))
    spread = window.spread(10.35)
    assert spread.count == 4
    assert spread.x == pytest.approx(0.5)
    assert spread.y == pytest.approx(0.03)
    assert spread.y_sd == pytest.approx(0.01)


def test_window_forgets_old_values():
    window = PoseWindow(window_s=1.0)
    window.add(0.0, Pose(0.5, 0.2, math.pi))
    window.add(2.0, Pose(0.5, 0.0, math.pi))
    assert window.spread(2.1).count == 1
    assert window.spread(5.0) is None


def test_angle_average_across_180():
    # 179°와 -179°의 평균은 0°가 아니라 180°
    window = PoseWindow()
    window.add(0.0, Pose(0.5, 0.0, math.radians(179)))
    window.add(0.1, Pose(0.5, 0.0, math.radians(-179)))
    spread = window.spread(0.2)
    assert abs(spread.theta_deg) == pytest.approx(180.0, abs=0.01)
    assert spread.theta_sd_deg == pytest.approx(1.0, abs=0.01)


def test_marker_line_texts():
    window = PoseWindow()
    window.add(0.0, Pose(0.5, 0.05, math.pi))
    line = marker_line(window.spread(0.1), MarkerLookStats(frames=1, found=1))
    assert "x=+0.50m" in line and "오른쪽 5.0cm" in line and "[1장]" in line
    missing = marker_line(None, MarkerLookStats())
    assert missing == "marker: 안 보임 (컬러 카메라 사진이 안 와요)"


def test_gyro_line():
    assert gyro_line(None) == "gyro: /imu 안 옴"
    assert gyro_line(math.radians(90)) == "gyro: 켠 뒤로 +90° (왼쪽 +)"


def test_frame_line_hints():
    assert frame_line((640, 480), "rgb8", 120, 0) == "사진 640x480 rgb8, 밝기 120, 네모 후보 0개"
    assert frame_line((640, 480), "rgb8", 20, 0).endswith("너무 어두워요")
    assert frame_line((640, 480), "rgb8", 240, 0).endswith("너무 밝아요(반사)")
    assert "못 읽어요" in frame_line((640, 480), "rgb8", 120, 3)


def test_drive_line():
    assert drive_line(None) == "주행: -"
    window = PoseWindow()
    window.add(0.0, Pose(0.5, -0.02, math.pi))
    assert drive_line(window.spread(0.1)) == "주행: 앞 x=+0.50m  왼쪽 2.0cm (±0.0)  (방향은 자이로)"
