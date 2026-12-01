"""forward_drive 테스트. 가짜 거리 값으로 시작·멈춤·시간 제한·장애물 판단을 확인한다."""

import pytest

from car.forward_drive import MAX_ALLOWED_SPEED_MPS, DriveState, ForwardDrive
from car.obstacle_sensor import ObstacleReading

NOW = 50.0
SPEED = 0.2


def reading(center_m: float | None, stamp: float = NOW) -> ObstacleReading:
    return ObstacleReading(
        stamp=stamp, left_m=None, center_m=center_m, right_m=None, unknown_ratio=0.99
    )


def started(max_run_s: float = 10.0) -> ForwardDrive:
    drive = ForwardDrive(max_speed_mps=SPEED, max_run_s=max_run_s)
    drive.start(NOW)
    return drive


def test_does_not_move_before_start():
    drive = ForwardDrive(max_speed_mps=SPEED)

    command = drive.update(reading(None), NOW)

    assert command.is_stop
    assert command.reason == "idle"


def test_drives_full_speed_when_path_is_clear():
    command = started().update(reading(None), NOW)

    assert command.speed_mps == pytest.approx(SPEED)
    assert command.reason == "clear"


def test_slows_then_stops_as_obstacle_gets_closer():
    drive = started()

    slow = drive.update(reading(0.55), NOW)
    stop = drive.update(reading(0.38), NOW)

    assert 0 < slow.speed_mps < SPEED
    assert slow.reason == "slow"
    assert stop.is_stop
    assert stop.reason == "obstacle"


def test_user_stop_wins_over_clear_path():
    drive = started()

    drive.stop()
    command = drive.update(reading(None), NOW)

    assert command.is_stop
    assert command.reason == "user_stop"
    assert drive.state is DriveState.USER_STOP


def test_stops_after_max_run_time():
    drive = started(max_run_s=5.0)

    command = drive.update(reading(None, stamp=NOW + 5.1), NOW + 5.1)
    later = drive.update(reading(None, stamp=NOW + 6.0), NOW + 6.0)

    assert command.is_stop
    assert command.reason == "time_limit"
    assert later.reason == "time_limit"


def test_stops_without_camera_data():
    command = started().update(None, NOW)

    assert command.is_stop
    assert command.reason == "no_data"


def test_restart_clears_blind_spot_memory():
    drive = started()
    drive.update(reading(0.25), NOW)
    assert drive.update(reading(None), NOW).reason == "blind_spot"

    drive.start(NOW + 1)  # 뒤로 물러난 뒤 다시 출발한다고 가정

    assert drive.update(reading(None, stamp=NOW + 1), NOW + 1).reason == "clear"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_speed_mps": 0.0},
        {"max_speed_mps": MAX_ALLOWED_SPEED_MPS + 0.01},
        {"max_run_s": 0.0},
    ],
)
def test_invalid_settings_are_rejected(kwargs):
    with pytest.raises(ValueError):
        ForwardDrive(**kwargs)
