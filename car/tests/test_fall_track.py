"""fall_track 테스트 (#46). 사람 상자 가운데만 가짜로 넣는다."""

import pytest

from car.fall_track import TrackConfig, off_center_deg, track_step

SIZE = (640, 480)


def test_centered_person_does_not_move_arm():
    step = track_step([(320, 240), (322, 238)], SIZE, pan_deg=0.0, tilt_offset_deg=0.0)
    assert step.pan_deg is None
    assert step.tilt_delta_deg is None


def test_person_far_left_and_up_moves_five_degrees_each():
    step = track_step([(40, 60)] * 3, SIZE, pan_deg=10.0, tilt_offset_deg=0.0)
    assert step.left_deg > 5 and step.up_deg > 5
    assert step.pan_deg == 15.0
    assert step.tilt_delta_deg == 5.0


def test_small_offset_inside_deadband_is_ignored():
    # 4° 안 (가운데에서 약 20px)
    step = track_step([(300, 255)] * 3, SIZE, pan_deg=0.0, tilt_offset_deg=0.0)
    assert step.pan_deg is None and step.tilt_delta_deg is None


def test_limits_stop_pan_and_tilt():
    at_edge = track_step([(0, 0)] * 3, SIZE, pan_deg=58.0, tilt_offset_deg=33.0)
    assert at_edge.pan_deg == 60.0
    assert at_edge.tilt_delta_deg == 2.0  # 위 35°까지만
    stuck = track_step([(0, 0)] * 3, SIZE, pan_deg=60.0, tilt_offset_deg=35.0)
    assert stuck.pan_deg is None and stuck.tilt_delta_deg is None
    down = track_step([(640, 480)] * 3, SIZE, pan_deg=-60.0, tilt_offset_deg=-20.0)
    assert down.pan_deg is None and down.tilt_delta_deg is None


def test_too_few_frames_means_not_seen():
    assert track_step([(100, 100)], SIZE, 0.0, 0.0) is None
    assert track_step([], SIZE, 0.0, 0.0) is None


def test_off_center_angle():
    assert off_center_deg(320, 640, 66.0, 640) == pytest.approx(0.0)
    assert off_center_deg(0, 640, 66.0, 640) == pytest.approx(33.0)
    assert off_center_deg(640, 640, 66.0, 640) == pytest.approx(-33.0)


def test_config_checks():
    with pytest.raises(ValueError):
        TrackConfig(step_max_deg=0)
    with pytest.raises(ValueError):
        TrackConfig(hfov_deg=200)


def test_arm_up_drive_is_capped():
    from car.fall_track import cap_arm_up_drive

    capped = cap_arm_up_drive({"vx": 0.3, "vy": -0.15, "wz": 1.0, "seq": 3})
    assert capped == {"vx": 0.15, "vy": -0.10, "wz": 0.5, "seq": 3}
    assert cap_arm_up_drive({"vx": 0.05, "vy": "x"}) == {"vx": 0.05, "vy": "x"}
