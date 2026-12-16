"""taught_poses (리더 팔로 가르친 집기 자세) 저장 · 검사 · 가짜 팔 재생"""

import pytest

import taught_poses as tp
from soarm import Robot


@pytest.fixture
def pose_dir(tmp_path, monkeypatch):  # 진짜 data/grab_poses 는 건드리지 않음
    monkeypatch.setattr(tp, "DIR", tmp_path / "grab_poses")
    monkeypatch.setattr(tp, "GRIPPER_FILE", tmp_path / "grab_poses" / "지금_집게.txt")
    return tmp_path


def _safe_pose(bot, lift=0):
    """가짜 팔 지금 자세 근처의, 가동범위 안 자세"""
    pos = bot.positions()
    return {s: Robot._clamp(s, pos[s] + (lift if s == 2 else 0)) for s in tp.ARM_IDS}


def test_save_and_get_roundtrip(pose_dir):
    bot = Robot("fake", connect=True)
    q = _safe_pose(bot)
    tp.save("remote", "정면24", "above", {**q, 6: 2000})  # 집게(6)는 저장 안 됨
    got = tp.get("remote", "정면24", "above")
    assert got == q and 6 not in got
    with pytest.raises(tp.PoseError, match="아직 안 가르쳤"):
        tp.get("remote", "정면24", "down")


def test_gripper_folders_are_separate(pose_dir):
    q = _safe_pose(Robot("fake"))
    tp.save("remote", "정면24", "down", q)
    tp.set_gripper("평행2지")  # 집게를 바꾸면 새 폴더 → 예전 자세는 남아 있음
    with pytest.raises(tp.PoseError):
        tp.get("remote", "정면24", "down")
    assert tp.get("remote", "정면24", "down", gripper=tp.DEFAULT_GRIPPER) == q


def test_rejects_bad_values(pose_dir):
    q = _safe_pose(Robot("fake"))
    with pytest.raises(tp.PoseError, match="값이 없어요"):
        tp.save("remote", "a", "above", {1: q[1]})
    with pytest.raises(tp.PoseError, match="0~4095"):
        tp.save("remote", "a", "above", {**q, 3: 5000})
    with pytest.raises(tp.PoseError, match="쓸 수 없어요"):
        tp.save("remote", "../x", "above", q)
    with pytest.raises(tp.PoseError, match="쓸 수 없어요"):
        tp.set_gripper("a/b")


REAL_DOWN = {
    1: 2101,
    2: 2931,
    3: 1168,
    4: 3255,
    5: 2235,
}  # 2026-12-08 실물로 가르친 리모컨 쥐는 자세 (팔 거의 다 뻗음)


def test_auto_above_is_straight_up():
    """쥐는 자세에서 집게 끝 6cm '바로 위' — 1번 · 5번 관절은 그대로, 손끝은 옆으로 안 움직임"""
    from arm_ik import arm_tip

    up = tp.auto_above(REAL_DOWN)
    assert up[1] == REAL_DOWN[1] and up[5] == REAL_DOWN[5]
    d = arm_tip(tp.raw_to_deg(up)) - arm_tip(tp.raw_to_deg(REAL_DOWN))
    assert abs(d[0]) < 0.003 and abs(d[1]) < 0.003 and abs(d[2] - tp.LIFT_M) < 0.003


def test_tip_report_guides_toward_target():
    """실물 사진(12:05 자세, 렌즈 앞 약 7cm · 집게 기울어짐) 과 같은 자세면 '앞으로 · 손목 세우기' 안내"""
    r = tp.tip_report({1: 1936, 2: 2447, 3: 2315, 4: 2650, 5: 1978})
    assert not r["ok"] and 6 < r["lens"] < 8
    assert any("앞으로" in t for t in r["tips"]) and any("손목" in t for t in r["tips"])


def test_auto_above_refuses_impossible():
    with pytest.raises(tp.PoseError, match="못 찾았어요"):
        tp.auto_above(REAL_DOWN, lift=0.30)  # 30cm 위는 팔이 닿지 않음
