"""팔 멈춤이 늦지 않는지 시험 (#219). 가상 팔(Robot("fake"))로 돌린다."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_skills import ArmSkills, Stopped  # noqa: E402
from soarm import Robot  # noqa: E402


def make_bot():
    bot = Robot("fake")
    bot.torque(True)  # 힘을 켜야 목표를 보낼 수 있다
    return bot


def make_skills(bot, quit_flag):
    return ArmSkills(bot, should_quit=quit_flag.is_set, log=lambda *_a: None)


def test_wait_inside_a_skill_ends_soon_after_stop():
    # 전에는 handover·align의 time.sleep 동안 멈춤을 확인하지 않았다
    quit_flag = threading.Event()
    skills = make_skills(make_bot(), quit_flag)
    threading.Timer(0.1, quit_flag.set).start()

    t0 = time.monotonic()
    with pytest.raises(Stopped):
        skills._sleep(5.0)
    assert time.monotonic() - t0 < 0.5


def test_move_sends_nothing_after_stop():
    # 멈춤이 켜진 뒤에는 새 목표를 보내지 않아야 한다 (전에는 보내고 나서 확인했다)
    bot = make_bot()
    quit_flag = threading.Event()
    skills = make_skills(bot, quit_flag)
    sent = []
    bot._move_positions = lambda raw, speed: sent.append(raw)
    quit_flag.set()

    with pytest.raises(Stopped):
        skills._move({1: 2500}, "test")
    assert sent == []


def test_grip_wait_ends_when_bot_is_stopped():
    # 집게가 목표에 닿기를 기다리는 동안에도 0.05초마다 확인해서 바로 그만둔다
    bot = make_bot()
    quit_flag = threading.Event()
    skills = make_skills(bot, quit_flag)
    bot.driver.get_position = lambda sid: None  # 끝까지 도착했다고 못 봄 → 원래는 4초 넘게 기다림
    threading.Timer(0.1, quit_flag.set).start()

    t0 = time.monotonic()
    with pytest.raises(Stopped):
        skills.grip(0)
    assert time.monotonic() - t0 < 1.0


@pytest.fixture
def real_actions():
    from sim_arm_actions import _real_actions_class

    cls = _real_actions_class()
    bot = make_bot()
    actions = cls(bot, should_quit=lambda: False, log=lambda *_a: None)
    stops = []
    bot.stop = lambda: stops.append(time.monotonic())
    return actions, stops, cls


def test_stop_when_idle_stops_the_arm_right_away(real_actions):
    actions, stops, _ = real_actions
    assert actions.stop() is True
    assert len(stops) == 1


def test_stop_during_an_action_stops_the_arm_without_waiting(real_actions):
    # 전에는 동작 중이면 bot.stop()을 부르지 않고 False만 돌려줬다
    actions, stops, _ = real_actions
    actions._idle.clear()  # 동작 중
    threading.Timer(0.1, actions._idle.set).start()  # 작업 스레드가 0.1초 뒤 그만둠

    t0 = time.monotonic()
    assert actions.stop() is True
    assert stops[0] - t0 < 0.05  # 첫 멈춤은 기다리지 않고 바로
    assert len(stops) == 2  # 작업이 그만둔 뒤 한 번 더 (멈춤 바로 앞에 보낸 목표를 지움)


def test_stop_reports_unconfirmed_when_the_action_never_quits(real_actions, monkeypatch):
    actions, stops, cls = real_actions
    monkeypatch.setitem(cls.stop.__globals__, "STOP_CONFIRM_S", 0.05)
    actions._idle.clear()  # 끝나지 않는 동작

    assert actions.stop() is False
    assert len(stops) == 1  # 팔은 멈췄지만 작업이 그만뒀는지는 확인 못 함
