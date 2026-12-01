"""cmd_vel_watchdog 테스트. 가짜 시각으로 명령이 끊기는 상황을 만든다."""

import pytest

from car.cmd_vel_watchdog import CmdVelWatchdog, WatchdogConfig, is_moving

NOW = 100.0


def test_stays_quiet_while_commands_keep_coming():
    dog = CmdVelWatchdog()

    for i in range(20):  # 0.1초마다 2초 동안
        dog.on_command(True, NOW + i * 0.1)
        assert not dog.check(NOW + i * 0.1 + 0.05)


def test_stops_when_moving_commands_stop_coming():
    dog = CmdVelWatchdog()
    dog.on_command(True, NOW)

    assert not dog.check(NOW + 0.5)
    assert dog.check(NOW + 0.51)
    assert dog.trips == 1


def test_sends_stop_only_once_per_silence():
    dog = CmdVelWatchdog()
    dog.on_command(True, NOW)

    assert dog.check(NOW + 0.6)
    assert not dog.check(NOW + 0.7)
    assert not dog.check(NOW + 5.0)
    assert dog.trips == 1


def test_silence_after_stop_command_is_fine():
    dog = CmdVelWatchdog()
    dog.on_command(True, NOW)
    dog.on_command(False, NOW + 0.1)  # 정상 노드가 0을 보내고 끝냄

    assert not dog.check(NOW + 10.0)


def test_watches_again_after_new_movement():
    dog = CmdVelWatchdog()
    dog.on_command(True, NOW)
    dog.check(NOW + 1.0)

    dog.on_command(True, NOW + 2.0)

    assert dog.moving
    assert dog.check(NOW + 2.6)
    assert dog.trips == 2


def test_quiet_before_any_command():
    assert not CmdVelWatchdog().check(NOW)


def test_custom_timeout():
    dog = CmdVelWatchdog(WatchdogConfig(timeout_s=1.0))
    dog.on_command(True, NOW)

    assert not dog.check(NOW + 0.8)
    assert dog.check(NOW + 1.1)


@pytest.mark.parametrize(
    ("speeds", "expected"),
    [
        ((0.0, 0.0, 0.0), False),
        ((1e-9, 0.0, -1e-9), False),
        ((0.15, 0.0, 0.0), True),
        ((-0.05, 0.0, 0.0), True),
        ((0.0, 0.1, 0.0), True),  # 메카넘 옆으로 가기
        ((0.0, 0.0, -0.3), True),
    ],
)
def test_is_moving(speeds, expected):
    assert is_moving(*speeds) is expected


@pytest.mark.parametrize("timeout", [0.0, -1.0])
def test_invalid_timeout_is_rejected(timeout):
    with pytest.raises(ValueError):
        WatchdogConfig(timeout_s=timeout)
