"""시간 기반 건네기 시험 (#304). 가상 팔(Robot("fake"))로 돌린다.

실물에서는 '뻗고 N초 뒤 놓기'로 바꿨다 (당김 감지가 안 돼서). 여기서는
세는 시간 · 멈춤이 오면 놓지 않음 · 집게가 안 벌어지면 든 채 물러남을 본다.
"""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import arm_skills  # noqa: E402
from arm_skills import ArmSkills, Stopped  # noqa: E402
from soarm import Robot  # noqa: E402


@pytest.fixture
def skills(monkeypatch):
    """가상 팔 + 자세 이동은 기록만 (가상 팔에 가르친 handover 자세가 없어서)"""
    monkeypatch.setattr(arm_skills, "HANDOVER_HOLD_S", 0.3)  # 시험은 짧게
    monkeypatch.setattr(arm_skills, "HANDOVER_LET_GO_S", 0.0)
    bot = Robot("fake")
    bot.torque(True)  # 힘을 켜야 목표를 보낼 수 있다
    quit_flag = threading.Event()
    sk = ArmSkills(bot, should_quit=quit_flag.is_set, log=lambda *_a: None)
    sk.poses_went = []
    sk.pose = lambda name, *a, **k: sk.poses_went.append(name)
    sk.holding = True
    sk.quit_flag = quit_flag
    return sk


def test_timed_handover_opens_after_hold_and_backs_off(skills):
    # 뻗고 → 세고 → 집게가 벌어짐 → 들고 있지 않음 → carry 로 물러남
    assert skills.handover(wait_s=10.0) is True
    assert skills.poses_went == ["handover", "carry"]
    assert skills.holding is False
    assert skills.bot.gripper_percent() > arm_skills.HANDOVER_OPEN_MIN


def test_stop_while_counting_does_not_open(skills, monkeypatch):
    # 세는 도중 멈춤이 오면 놓지 않고 그 자리에서 Stopped (사람이 아직 안 잡았을 수 있음)
    monkeypatch.setattr(arm_skills, "HANDOVER_HOLD_S", 3.0)
    threading.Timer(0.3, skills.quit_flag.set).start()
    before = skills.bot.gripper_percent()
    with pytest.raises(Stopped):
        skills.handover(wait_s=10.0)
    assert skills.bot.gripper_percent() == before
    assert skills.holding is True
    assert skills.poses_went == ["handover"]  # 물러나지도 않음


def test_gripper_that_does_not_open_keeps_holding(skills):
    # 집게가 안 벌어지면(물건이 끼어 있음) 놓았다고 하지 않고 든 채 carry 로
    skills.bot.gripper_percent = lambda: 0.0
    assert skills.handover(wait_s=10.0) is False
    assert skills.holding is True
    assert skills.poses_went == ["handover", "carry"]


def test_hold_stays_inside_service_wait(skills, monkeypatch):
    # 서비스가 준 기다림(wait_s)보다 오래 세지 않는다: wait_s - 1초까지
    monkeypatch.setattr(arm_skills, "HANDOVER_HOLD_S", 30.0)
    said = []
    skills.log = said.append
    skills.handover(wait_s=1.2)
    assert any("0초 뒤 놓아요" in s for s in said)
