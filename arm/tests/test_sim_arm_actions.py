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
