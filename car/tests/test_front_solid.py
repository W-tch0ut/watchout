import numpy as np
import pytest

from car.depth_obstacle import CameraIntrinsics
from car.front_solid import FrontSolid, front_solid

CAM = CameraIntrinsics(width=64, height=48, fx=50.0, fy=50.0, cx=31.5, cy=23.5)


def solid(depth, distance=0.5):
    return front_solid(
        depth,
        CAM,
        distance,
        camera_height_m=0.093,
        camera_pitch_deg=0.0,
        max_height_m=0.55,
        pixel_step=1,
    )


def test_person_legs_in_front_are_all_near():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 20:44] = 500  # 다리·정강이가 길 가운데를 막음

    result = solid(depth)

    assert result.behind == 0
    assert result.ratio == pytest.approx(1.0)


def test_thin_legs_with_person_behind_look_mostly_behind():
    # 2026-12-10 실물: 다리가 가는 물건 바로 뒤에 앉은 주인. 그 사이로 주인 다리가 보인다
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 22:42] = 900  # 뒤 0.9m의 사람 다리
    for col in (20, 21, 42, 43):
        depth[:, col] = 500  # 물건의 가는 다리

    result = solid(depth)

    assert result.near > 0
    assert result.behind > result.near
    assert result.ratio < 0.5


def test_floor_and_far_wall_are_not_counted():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 20:44] = 500
    depth[40:, :] = 300  # 바닥 아래쪽 (높이 3cm 밑)
    depth[:5, 20:44] = 2500  # 멀리 있는 벽 (뒤 칸보다 멀다)

    result = solid(depth)

    assert result.behind == 0
    assert result.ratio == pytest.approx(1.0)


def test_top_height_of_person_legs_is_high():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 20:44] = 500
    assert solid(depth).top_m > 0.25


def test_low_object_like_tape_measure_has_low_top():
    """2026-12-11 실물: 바닥의 줄자(약 5cm) 앞에서 "사람"으로 보고 섰다 (뒤 80cm 안은 비었다)."""
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[27:30, 26:38] = 500  # 높이 약 3~6cm
    result = solid(depth)
    assert result.ratio == pytest.approx(1.0)
    assert result.top_m < 0.08


def test_wide_front_blocks_wide_width():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 20:44] = 500  # 약 24cm 폭으로 길을 막음 (발·정강이·소파 앞면)
    assert solid(depth).width_m == pytest.approx(0.24, abs=0.03)


def test_thin_legs_block_narrow_width():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[:, 22:42] = 900  # 뒤 사람
    for col in (20, 21, 42, 43):
        depth[:, col] = 500  # 물건의 가는 다리 둘 (각 약 2cm)
    assert solid(depth).width_m <= 0.06


def test_no_near_points_has_no_width():
    depth = np.zeros((48, 64), dtype=np.uint16)
    result = solid(depth)
    assert result.width_m is None and result.top_m is None


def test_too_few_points_gives_no_ratio():
    depth = np.zeros((48, 64), dtype=np.uint16)
    depth[10:12, 30] = 500

    assert solid(depth).ratio is None
    assert FrontSolid(near=3, behind=2).ratio is None
    assert FrontSolid(near=15, behind=5).ratio == pytest.approx(0.75)


def test_shape_mismatch_raises():
    with pytest.raises(ValueError):
        solid(np.zeros((10, 10), dtype=np.uint16))
