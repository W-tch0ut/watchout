"""잡았나 판단 시험 — 진짜 팔 대신 숫자만 돌려주는 가짜 팔을 씀.

.venv\\Scripts\\python.exe -m pytest tests/test_grip_check.py -q
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_skills import GRASP_LOAD, GRASP_MIN, ArmSkills  # noqa: E402
from soarm.robot import Robot  # noqa: E402


class FakeBot:
    """그리퍼 닫힘 정도(%)와 모터 힘만 알려 주는 가짜 팔"""

    def __init__(self, pct, load):
        self.pct, self.load = pct, load

    def gripper_percent(self):
        return self.pct

    def gripper_load(self):
        return self.load


def skills(bot):
    s = ArmSkills.__new__(ArmSkills)  # 진짜 팔 연결(__init__) 없이 판단 함수만 쓰기
    s.bot, s.log = bot, lambda *_: None  # 기록은 버림
    return s


def test_hard_object_is_held():
    # 단단한 물체: 그리퍼가 덜 닫힘 → 힘과 상관없이 잡음
    assert skills(FakeBot(GRASP_MIN + 10, 0))._holding()[0]


def test_soft_object_is_held_by_load():
    # 말랑한 공: 끝까지 닫혔어도(1%) 모터가 세게 누름 → 잡음 (2026-12-01 놓친 경우)
    assert skills(FakeBot(1.0, GRASP_LOAD + 20))._holding()[0]


def test_empty_hand():
    # 빈손: 끝까지 닫히고 힘도 약함(실측 40) → 빈손
    assert not skills(FakeBot(1.0, 40))._holding()[0]


def test_load_unknown_falls_back_to_percent():
    # 힘을 못 읽는 팔(None)은 닫힘 정도로만 판단
    assert not skills(FakeBot(1.0, None))._holding()[0]
    assert skills(FakeBot(GRASP_MIN + 1, None))._holding()[0]


class FakeDriver:
    def __init__(self, loads):
        self.loads = iter(loads)

    def get_load(self, _sid):
        return next(self.loads)


def test_gripper_load_averages_size():
    r = Robot.__new__(Robot)
    r.driver = FakeDriver([-80, 70, None, 90, -60])  # 방향(+/-)은 무시, 못 읽은 값(None)은 빼기
    assert r.gripper_load() == 75.0


def test_gripper_load_none_when_unreadable():
    r = Robot.__new__(Robot)
    r.driver = FakeDriver([None] * 5)
    assert r.gripper_load() is None
