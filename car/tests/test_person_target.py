"""person_target 테스트. 가짜 거리 사진에 사람(다리)과 배경을 그려서 확인한다."""

import math

import numpy as np
import pytest

from car.depth_obstacle import CameraIntrinsics
from car.person_detector import PersonBox
from car.person_target import bearing_rad, make_targets, person_distance_m

CAM = CameraIntrinsics(width=64, height=48, fx=50.0, fy=50.0, cx=31.5, cy=23.5)
BOX = PersonBox(x0=20, y0=5, x1=40, y1=45, score=0.9)


def scene(person_mm: int, background_mm: int = 3000) -> np.ndarray:
    """배경 앞에 사람 다리 두 개가 서 있고, 다리 사이로 배경이 보이는 거리 사진."""
    depth = np.full((CAM.height, CAM.width), background_mm, dtype=np.uint16)
    depth[5:45, 24:29] = person_mm  # 왼쪽 다리
    depth[5:45, 32:37] = person_mm  # 오른쪽 다리
    return depth


def test_distance_uses_person_not_background_between_legs():
    assert person_distance_m(scene(1500), BOX) == pytest.approx(1.5)


def test_distance_is_none_when_depth_is_missing():
    depth = np.zeros((CAM.height, CAM.width), dtype=np.uint16)  # 너무 가깝거나 검은 옷

    assert person_distance_m(depth, BOX) is None


def test_distance_is_none_for_box_outside_image():
    outside = PersonBox(x0=100, y0=100, x1=120, y1=140, score=0.9)

    assert person_distance_m(scene(1500), outside) is None


def test_bearing_is_positive_to_the_right():
    right = PersonBox(x0=50, y0=0, x1=60, y1=40, score=0.9)  # 가운데 55
    left = PersonBox(x0=0, y0=0, x1=10, y1=40, score=0.9)  # 가운데 5

    assert bearing_rad(right, CAM) == pytest.approx(math.atan2(55 - 31.5, 50))
    assert bearing_rad(right, CAM) > 0 > bearing_rad(left, CAM)


def test_make_targets_combines_direction_and_distance():
    targets = make_targets([BOX], scene(1200), CAM, stamp=7.0)

    assert len(targets) == 1
    assert targets[0].distance_m == pytest.approx(1.2)
    assert targets[0].bearing_rad == pytest.approx(bearing_rad(BOX, CAM))
    assert targets[0].stamp == 7.0


def test_make_targets_rejects_wrong_depth_size():
    with pytest.raises(ValueError, match="does not match"):
        make_targets([BOX], np.zeros((10, 10), dtype=np.uint16), CAM, stamp=0.0)
