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
    s.should_quit = lambda: False  # 기다리는 동안 멈춤 확인을 하므로 (#219)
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


# ── 실패 이유 기록 (fail_reason · align_cm) ─────────────────────────────


class FakeAligner:
    """손목 카메라 위치 맞춤 흉내: 정해 둔 이동량을 차례로 돌려줌 (None = 안 보임)"""

    ready = True

    def __init__(self, moves):
        self.moves = iter(moves)

    def step(self, _names, _base_angle=0.0):
        return next(self.moves)


def picker(pct, load, moves=None):
    s = skills(FakeBot(pct, load))
    s.grip = lambda *_a, **_k: None  # 팔을 실제로 움직이는 부분은 흉내만
    s.reach = lambda *_a, **_k: None
    s._ease_grip = lambda: None  # 단단한 물체 힘 풀기도 흉내만
    s.aligner = FakeAligner(moves) if moves is not None else None
    s.sim = None
    return s


def no_wait(monkeypatch):
    import arm_skills

    monkeypatch.setattr(arm_skills.time, "sleep", lambda _s: None)  # 기다리는 시간 없애기
    monkeypatch.setattr(arm_skills, "check_reach", lambda _xyz: (True, ""))


def test_reason_out_of_reach(monkeypatch):
    import arm_skills

    monkeypatch.setattr(arm_skills, "check_reach", lambda _xyz: (False, "너무 멂"))
    s = picker(1.0, 40)
    assert not s.pick_at((0.5, 0.0, -0.09))
    assert s.fail_reason == "닿지 않음: 너무 멂"


def test_reason_not_seen(monkeypatch):
    no_wait(monkeypatch)
    s = picker(1.0, 40, moves=[None])
    assert not s.pick_at((0.24, 0.0, -0.09), names=["orange"])
    assert s.fail_reason.startswith("카메라에 안 보임")


def test_reason_too_far(monkeypatch):
    # 오전 시험 의심 경우: 한 번에 4cm 씩 두 번 고치려 함 → 처음 자리에서 8cm > 6cm → 그만
    no_wait(monkeypatch)
    s = picker(1.0, 40, moves=[(0.04, 0.0), (0.04, 0.0)])
    assert not s.pick_at((0.24, 0.0, -0.09), names=["orange"])
    assert s.fail_reason.startswith("위치 차이 8.0cm")
    assert s.align_cm == 8.0


def test_reason_closed_empty(monkeypatch):
    no_wait(monkeypatch)
    s = picker(1.0, 40, moves=[(0.01, 0.0), (0.0, 0.0)])
    assert not s.pick_at((0.24, 0.0, -0.09), names=["orange"])
    assert s.fail_reason.startswith("닫았는데 빈손")
    assert s.align_cm == 1.0  # 1cm 고친 뒤 맞음


def test_success_has_no_reason(monkeypatch):
    no_wait(monkeypatch)
    s = picker(30.0, 200, moves=[(0.0, 0.0)])
    assert s.pick_at((0.24, 0.0, -0.09), names=["orange"])
    assert s.fail_reason == "" and s.align_cm == 0.0


def _grab_heights(monkeypatch, grip_dy):
    """GRIP_DY 를 정해 집기를 흉내 내고, 팔이 '물체 높이' 로 내려간 자리 (x, y) 를 돌려줌"""
    import arm_skills

    no_wait(monkeypatch)
    monkeypatch.setattr(arm_skills, "GRIP_DY", grip_dy)
    s = picker(30.0, 200, moves=[(0.0, 0.0)])
    went = []
    s.reach = lambda xyz, _speed, label, **_k: went.append((label, xyz))  # 어디로 갔는지 적기
    assert s.pick_at((0.24, 0.0, -0.09), names=["orange"])
    return [xyz[:2] for label, xyz in went if label == "물체 높이"][0]


def test_grip_dy_zero_goes_straight_down(monkeypatch):
    assert _grab_heights(monkeypatch, 0.0) == (0.24, 0.0)  # 기본: 맞춘 자리 그대로 내려감


def test_grip_dy_shifts_sideways(monkeypatch):
    x, y = _grab_heights(monkeypatch, 0.01)  # 1cm (팔 왼쪽 + = 차 앞에서 볼 때 오른쪽)
    assert x == 0.24 and abs(y - 0.01) < 1e-9
