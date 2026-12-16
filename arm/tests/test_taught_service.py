"""팔 서비스가 '가르친 자세 집기·재기'(taught_grab)를 부르는 방식 시험. 실물 팔·카메라는 쓰지 않는다."""

import importlib.util
from pathlib import Path

import pytest

import config
import taught_grab
from arm_service import Stopped
from arm_skills import Stopped as SkillStopped
from soarm import Robot
from vision.object_finder import ChipBusy

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "30_arm_service.py"


@pytest.fixture
def svc(monkeypatch):
    spec = importlib.util.spec_from_file_location("arm_service_run", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(taught_grab, "available", lambda target: target == "remote")
    actions = mod.RealActions(Robot("fake"), should_quit=lambda: False, log=lambda *a: None)
    calls = []
    monkeypatch.setattr(actions.skills, "fold", lambda *a, **k: calls.append("fold"))
    monkeypatch.setattr(actions.skills, "carry", lambda *a, **k: calls.append("carry"))
    monkeypatch.setattr(actions.skills, "pick_at", lambda *a, **k: calls.append("pick_at") or True)
    actions.calls = calls
    return actions


def grab_returns(monkeypatch, *result):
    monkeypatch.setattr(taught_grab, "grab", lambda *a, **k: result)


def test_unprepared_object_uses_old_way(svc):
    """자세·기준 파일이 없는 물건(새로 받은 저장소 포함)은 예전 방식 그대로"""
    assert svc.grab("cup", (config.PICK_DIST + config.ARM_OFFSET_X, 0.0)).picked
    assert svc.calls == ["pick_at", "carry"]


def test_switch_off(svc, monkeypatch):
    monkeypatch.setenv("MOBILE_ARM_TAUGHT_GRAB", "0")
    assert svc.grab("remote", (config.PICK_DIST + config.ARM_OFFSET_X, 0.0)).picked
    assert "pick_at" in svc.calls
    assert svc.measure("remote").reason == "not_ready"


def test_taught_grab_success_remembers_spot(svc, monkeypatch):
    grab_returns(monkeypatch, True, "", {"offset_cm": [1.0, -2.0]})
    assert svc.grab("remote", None).picked  # 차 좌표 없이도 됨
    assert svc.calls == ["carry"]
    assert svc._pick_xyz[:2] == pytest.approx((0.25, -0.02))


def test_mode_none_has_no_offset(svc, monkeypatch):
    grab_returns(monkeypatch, True, "", {"offset_cm": None})
    assert svc.grab("remote", None).picked
    assert svc._pick_xyz[:2] == pytest.approx((0.24, 0.0))


@pytest.mark.parametrize(
    "why, fail_reason, retry",
    [("empty", "닫았는데 빈손", True), ("empty", "내려가다 막힘", False), ("too_far", "", False)],
)
def test_failure_folds_and_reports_reading(svc, monkeypatch, why, fail_reason, retry):
    info = {"fail_reason": fail_reason, "report": {"angle": 3.0, "offset_cm": [5.0, 1.0]}}
    grab_returns(monkeypatch, False, why, info)
    r = svc.grab("remote", None)
    assert (r.picked, r.reason, r.retry) == (False, why, retry)
    assert (r.angle, r.offset_cm) == (3.0, [5.0, 1.0])
    assert svc.calls == ["fold"]


def test_chip_busy_does_not_move(svc, monkeypatch):
    def busy(*a, **k):
        raise ChipBusy("차 노드가 씀")

    monkeypatch.setattr(taught_grab, "grab", busy)
    monkeypatch.setattr(taught_grab, "measure_only", busy)
    assert svc.grab("remote", None).reason == "chip_busy"
    assert svc.measure("remote").reason == "chip_busy"
    assert svc.calls == []


def test_measure_held_only_right_after_measure(svc, monkeypatch):
    """연속 measure 만 접었다 펴지 않는다. 다른 동작이나 stop 뒤에는 처음부터"""
    seen = []

    def measure_only(*a, held=False, **k):
        seen.append(held)
        return True, "", {"angle": 0.0, "offset_cm": [0.1, 0.2]}

    monkeypatch.setattr(taught_grab, "measure_only", measure_only)
    r = svc.measure("remote")
    assert r.measured and r.angle == 0.0 and r.offset_cm == [0.1, 0.2]
    svc.measure("remote")
    svc._act(lambda: None)
    svc.measure("remote")
    svc.stop()
    svc.measure("remote")
    assert seen == [False, True, False, False]


def test_measure_failures(svc, monkeypatch):
    def fail(error):
        def f(*a, **k):
            raise error

        return f

    monkeypatch.setattr(taught_grab, "measure_only", fail(taught_grab.HoldNotReached("처짐")))
    assert svc.measure("remote").reason == "not_reached"
    monkeypatch.setattr(taught_grab, "measure_only", fail(taught_grab.TaughtGrabError("기준")))
    assert svc.measure("remote").reason == "not_ready"
    assert not svc._measure_held
    monkeypatch.setattr(taught_grab, "measure_only", fail(SkillStopped("stop")))
    with pytest.raises(Stopped):
        svc.measure("remote")
