"""가상 세계로 팔 서비스 전체 흐름 시험: look → (차가 물건 앞에) → grab → release → fold.

실제 차에서 쓰는 RealActions(scripts/30_arm_service.py)에 가상 팔만 끼워서 돌린다.
가상 서보는 실물 속도대로 움직여 한 번에 약 1분 걸리므로, 시험에서는 서보가 바로 도착하게 한다.
"""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from soarm import fake  # noqa: E402

WAIT = 60.0


@pytest.fixture
def instant_servos(monkeypatch):
    """가상 서보가 목표로 바로 도착 (속도 레지스터 무시)"""

    def step(self):
        if self.mem[fake.TORQUE]:
            self._pos = float(self.get16(fake.GOAL))
        self.set16(fake.PRESENT, int(round(self._pos)))

    monkeypatch.setattr(fake.FakeServo, "step", step)


def _run(service, command):
    service.handle(command)
    assert service.wait_idle(WAIT)


def test_full_arm_steps_in_sim_world(instant_servos):
    from sim_arm_actions import grab_command, make_sim_service, place_car_at_object

    sent = []
    service, world = make_sim_service(sent.append, log=lambda *_a: None)

    _run(service, {"cmd": "pose", "name": "look", "id": "p1"})
    place_car_at_object(world)  # 차가 2단계(물건 앞에 가기)를 끝낸 것처럼
    _run(service, grab_command(world, "cup", "g1"))
    _run(service, {"cmd": "release", "id": "r1"})
    _run(service, {"cmd": "pose", "name": "fold", "id": "p2"})

    results = {m["id"]: m["result"] for m in sent if m["state"] == "done"}
    assert results == {"p1": "pose_ok", "g1": "picked", "r1": "released", "p2": "pose_ok"}
    assert world.obj["held"]  # 가상 물건이 사람 손으로 감 (집었다가 건넴)
    # 차와의 약속: 동작마다 같은 id로 working 뒤에 done 한 번
    for cmd_id in results:
        states = [m["state"] for m in sent if m["id"] == cmd_id]
        assert states[0] == "working" and states[-1] == "done" and states.count("done") == 1


def test_grab_too_far_is_refused_with_retry(instant_servos):
    """차가 물건 앞에 오기 전(물건이 1m 넘게 떨어짐)에 grab 하면 팔은 뻗지 않고 out_of_reach + retry"""
    from sim_arm_actions import grab_command, make_sim_service

    sent = []
    service, world = make_sim_service(sent.append, log=lambda *_a: None)

    _run(service, grab_command(world, "cup", "g1"))

    answer = [m for m in sent if m["state"] == "done"][0]
    assert answer["result"] == "failed"
    assert answer["reason"] == "out_of_reach"
    assert answer["retry"] is True
    assert not world.obj["held"]


def test_stop_during_sim_grab_wins(instant_servos):
    from sim_arm_actions import grab_command, make_sim_service, place_car_at_object

    sent = []
    service, world = make_sim_service(sent.append, log=lambda *_a: None)
    place_car_at_object(world)
    service.handle(grab_command(world, "cup", "g1"))
    threading.Event().wait(0.3)  # 잡기가 시작된 뒤

    service.handle({"cmd": "stop", "id": "s1"})
    assert service.wait_idle(WAIT)

    assert [m["result"] for m in sent if m["id"] == "g1" and m["state"] == "done"] == ["stopped"]


def test_place_back_puts_object_where_it_was_picked(instant_servos):
    """낙상 신호(잡기 단계): 집은 자리에 다시 내려놓고 접은 뒤 placed"""
    from sim_arm_actions import grab_command, make_sim_service, place_car_at_object

    sent = []
    service, world = make_sim_service(sent.append, log=lambda *_a: None)
    place_car_at_object(world)
    _run(service, grab_command(world, "cup", "g1"))
    actions = service._actions
    picked_at = actions._pick_xyz

    _run(service, {"cmd": "place", "where": "back", "id": "pl1"})

    answer = [m for m in sent if m["id"] == "pl1" and m["state"] == "done"][0]
    assert answer["result"] == "placed" and answer["held"] is True
    assert picked_at is not None and actions._pick_xyz is None
    assert not actions.skills.holding
    assert actions.skills.is_folded()


@pytest.mark.parametrize("side", ["left", "right"])
def test_place_side_reaches_floor_beside_car(instant_servos, side):
    """주인한테 가는 단계: 차 옆 바닥 자리가 팔에 닿고 놓은 뒤 접는다"""
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    service._actions.skills.holding = True  # 물건을 든 채 주인한테 가는 중

    _run(service, {"cmd": "place", "where": "side", "dir": side, "id": "pl2"})

    answer = [m for m in sent if m["id"] == "pl2" and m["state"] == "done"][0]
    assert answer["result"] == "placed" and answer["held"] is True


def test_place_back_without_pick_is_no_spot(instant_servos):
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    service._actions.skills.holding = True  # 들고는 있는데 집은 자리 기록이 없음 (서비스 다시 켬)

    _run(service, {"cmd": "place", "where": "back", "id": "pl3"})

    answer = [m for m in sent if m["id"] == "pl3" and m["state"] == "done"][0]
    assert answer["result"] == "failed" and answer["reason"] == "no_spot"


def test_place_when_empty_does_not_move(instant_servos):
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    bot = service._actions.bot
    bot.gripper(70)  # 빈손 팔은 건네기·집기 실패 뒤 그리퍼가 벌어져 있다
    bot.wait_until_settled(timeout=2)
    before = bot.positions()

    _run(service, {"cmd": "place", "where": "side", "dir": "left", "id": "pl4"})

    answer = [m for m in sent if m["id"] == "pl4" and m["state"] == "done"][0]
    assert answer["result"] == "placed" and answer["held"] is False
    assert bot.positions() == before


def test_place_blocked_above_floor_keeps_holding(instant_servos, monkeypatch):
    """내려가다 바닥보다 위에서 막히면(손·발일 수 있음) 놓지 않고 그 자리에서 멈춘다"""
    import arm_skills
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    skills = service._actions.skills
    skills.holding = True
    real_tip = arm_skills.arm_tip
    monkeypatch.setattr(arm_skills, "arm_tip", lambda q: real_tip(q) + [0, 0, 0.05])  # 5cm 위
    opened = []
    monkeypatch.setattr(skills, "grip", lambda pct, speed=300: opened.append(pct))

    _run(service, {"cmd": "place", "where": "side", "dir": "left", "id": "pl5"})

    answer = [m for m in sent if m["id"] == "pl5" and m["state"] == "done"][0]
    assert answer["result"] == "failed" and answer["reason"] == "blocked"
    assert opened == [] and skills.holding


def test_place_release_stuck_keeps_holding(instant_servos, monkeypatch):
    """놓으려고 벌렸는데 집게가 안 벌어지면(물건이 끼어 있음) 손을 빼지 않고 멈춘다"""
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    skills = service._actions.skills
    skills.holding = True
    monkeypatch.setattr(skills, "sim", None)  # 실제 팔처럼 벌어졌는지 확인하게
    monkeypatch.setattr(skills, "grip", lambda pct, speed=300: None)  # 집게가 안 움직임

    _run(service, {"cmd": "place", "where": "side", "dir": "left", "id": "pl6"})

    answer = [m for m in sent if m["id"] == "pl6" and m["state"] == "done"][0]
    assert answer["result"] == "failed" and answer["reason"] == "release_stuck"
    assert skills.holding


def test_place_side_answers_folded(instant_servos):
    """놓고 접기까지 끝나면 folded true"""
    from sim_arm_actions import make_sim_service

    sent = []
    service, _ = make_sim_service(sent.append, log=lambda *_a: None)
    service._actions.skills.holding = True

    _run(service, {"cmd": "place", "where": "side", "dir": "right", "id": "pl7"})

    answer = [m for m in sent if m["id"] == "pl7" and m["state"] == "done"][0]
    assert answer["result"] == "placed" and answer["folded"] is True
