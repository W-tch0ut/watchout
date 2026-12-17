"""움직이는 동안 관절 값을 못 읽을 때 (#263). 가상 팔(Robot("fake"))로 돌린다."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_skills import READ_LOST_S, ArmSkills, known_error_deg  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402


def make_skills():
    bot = Robot("fake")
    bot.torque(True)
    skills = ArmSkills(bot, should_quit=threading.Event().is_set, log=lambda *_a: None)
    return bot, skills


def test_known_error_skips_unread_joints_and_says_none_when_all_missing():
    assert known_error_deg({1: 2048, 2: 1000}, {1: 2048, 2: None}) == 0
    assert known_error_deg({1: 2048, 2: 1000}, {1: None, 2: None}) is None


def test_move_stops_with_clear_error_when_no_joint_answers():
    # 전에는 max()가 빈 값 오류(ValueError)로 끝나 원인을 알 수 없었다
    bot, skills = make_skills()
    bot.positions = lambda: {sid: None for sid in range(1, 7)}
    stops = []
    bot.stop = lambda **_k: stops.append(True)

    t0 = time.monotonic()
    with pytest.raises(RobotError, match="12V"):
        skills._move({1: 2500}, "test")
    assert time.monotonic() - t0 < READ_LOST_S + 1.0
    assert stops  # 멈춤을 보내고 끝낸다


def test_move_rides_over_a_short_read_gap():
    # 한두 번 못 읽는 것은 넘어가고 끝까지 간다
    bot, skills = make_skills()
    real = bot.positions
    misses = {"n": 2}

    def flaky():
        if misses["n"] > 0:
            misses["n"] -= 1
            return {sid: None for sid in range(1, 7)}
        return real()

    bot.positions = flaky
    skills._move({1: 2100}, "test")
    assert misses["n"] == 0
