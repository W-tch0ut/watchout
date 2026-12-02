"""arm_handoff 테스트: 팔이 잡는 동안 차 노드가 받을 명령 (#122)."""

import pytest

from car.arm_handoff import ArmHandoff, Gate, gate_message
from demo.protocol import ArmStatus, Command


def command(name: str, source: str = "button") -> Command:
    return Command(cmd=name, source=source, gesture=None, ts=0, args={})


WORKING = ArmStatus(state="working", result="", cmd_id="g1")
PICKED = ArmStatus(state="done", result="picked", cmd_id="g1")


def grabbing(now: float = 0.0) -> ArmHandoff:
    handoff = ArmHandoff()
    handoff.on_arm_status(WORKING, now)
    return handoff


def test_not_grabbing_accepts_phone_commands():
    handoff = ArmHandoff()

    assert not handoff.active
    assert handoff.decide(command("approach")) is Gate.ACCEPT
    assert handoff.decide(command("move")) is Gate.ACCEPT


def test_not_grabbing_refuses_arm_moves():
    handoff = ArmHandoff()

    assert handoff.decide(command("move", source="arm")) is Gate.NOT_GRABBING


@pytest.mark.parametrize("name", ["move", "turn", "strafe"])
def test_grabbing_accepts_arm_moves(name):
    assert grabbing().decide(command(name, source="arm")) is Gate.ACCEPT


@pytest.mark.parametrize("name", ["approach", "move", "grab"])
def test_grabbing_refuses_phone_and_watch_commands(name):
    assert grabbing().decide(command(name, source="gesture")) is Gate.BUSY


def test_grabbing_refuses_non_motion_arm_commands():
    assert grabbing().decide(command("approach", source="arm")) is Gate.BUSY


@pytest.mark.parametrize("source", ["gesture", "voice", "arm"])
def test_stop_is_always_accepted(source):
    assert grabbing().decide(command("stop", source=source)) is Gate.ACCEPT
    assert ArmHandoff().decide(command("stop", source=source)) is Gate.ACCEPT


def test_done_ends_grabbing():
    handoff = grabbing()

    handoff.on_arm_status(PICKED, 1.0)

    assert not handoff.active
    assert handoff.decide(command("approach")) is Gate.ACCEPT


def test_working_signal_lost_stops_once():
    handoff = grabbing(now=0.0)
    handoff.on_arm_status(WORKING, 3.0)

    assert not handoff.check(7.9)  # 마지막 working 뒤 4.9초
    assert handoff.check(8.1)  # 5초 넘음 → 멈춤
    assert not handoff.active
    assert not handoff.check(9.0)  # 한 번만 알린다


def test_skip_obstacle_check_only_for_arm_while_grabbing():
    assert grabbing().skip_obstacle_check(command("move", source="arm"))
    assert not grabbing().skip_obstacle_check(command("move", source="button"))
    assert not ArmHandoff().skip_obstacle_check(command("move", source="arm"))


def test_gate_messages():
    assert "멈춤만" in gate_message(Gate.BUSY)
    assert "잡는 중이 아니라" in gate_message(Gate.NOT_GRABBING)
    assert gate_message(Gate.ACCEPT) == ""


def test_timeout_must_be_positive():
    with pytest.raises(ValueError):
        ArmHandoff(timeout_s=0)
