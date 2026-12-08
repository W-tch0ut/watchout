"""팔 서비스 판단 시험 (#123). 진짜 팔 대신 가짜 ArmActions를 쓴다."""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_service import ArmService, GrabResult, Stopped, synced_speeds, twist_goal  # noqa: E402

WAIT = 2.0


class FakeActions:
    """부른 순서를 적어 두는 가짜 팔. hold=True면 stop이 올 때까지 동작이 끝나지 않는다."""

    def __init__(self, grab_result=None, released=True, hold=False):
        self.calls = []
        self.grab_result = grab_result or GrabResult(True)
        self.released = released
        self.hold = hold
        self.started = threading.Event()
        self.stopped = threading.Event()

    def _work(self):
        self.started.set()
        if self.hold and self.stopped.wait(WAIT):
            raise Stopped()

    def pose(self, name):
        self.calls.append(("pose", name))
        self._work()

    def look(self, pan_deg):
        self.calls.append(("look", pan_deg))
        self._work()

    def pan(self, pan_deg):
        self.calls.append(("pan", pan_deg))
        self._work()

    def tilt(self, deg):
        self.calls.append(("tilt", deg))
        self._work()

    def twist(self, deg):
        self.calls.append(("twist", deg))
        self._work()

    def grab(self, target, car_xy_m):
        self.calls.append(("grab", target, car_xy_m))
        self._work()
        return self.grab_result

    def release(self, wait_s):
        self.calls.append(("release", wait_s))
        self._work()
        return self.released

    def stop(self):
        self.calls.append(("stop",))
        self.stopped.set()

    def camera(self, on):
        if on == "broken":
            raise RuntimeError("no camera")
        self.calls.append(("camera", on))


def make(actions=None, **kwargs):
    sent = []
    actions = actions or FakeActions()
    service = ArmService(actions, sent.append, clock=lambda: 1.0, log=lambda _msg: None, **kwargs)
    return service, actions, sent


def done(sent, cmd_id):
    return [m for m in sent if m["state"] == "done" and m["id"] == cmd_id]


def test_pose_runs_and_answers_with_same_id():
    service, actions, sent = make()

    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    assert service.wait_idle(WAIT)

    assert actions.calls == [("pose", "look")]
    assert sent[0] == {"id": "p1", "state": "working", "ts": 1000, "step": "pose"}
    assert done(sent, "p1")[0]["result"] == "pose_ok"


@pytest.mark.parametrize("name", ["handover", "dance", None])
def test_unknown_pose_is_refused_without_moving(name):
    service, actions, sent = make()

    service.handle({"cmd": "pose", "name": name, "id": "p2"})

    assert actions.calls == []
    assert done(sent, "p2")[0]["result"] == "failed"
    assert done(sent, "p2")[0]["reason"] == "bad_command"


def test_look_with_pan_and_limit():
    service, actions, sent = make()

    service.handle({"cmd": "look", "pan_deg": -30, "id": "l1"})
    service.wait_idle(WAIT)
    service.handle({"cmd": "look", "pan_deg": 90, "id": "l2"})

    assert actions.calls == [("look", -30.0)]
    assert done(sent, "l1")[0]["result"] == "pose_ok"
    assert done(sent, "l2")[0]["reason"] == "bad_command"


def test_grab_passes_car_position_in_meters_and_reports_picked():
    service, actions, sent = make()

    service.handle({"cmd": "grab", "target": "cup", "x_cm": 30, "y_cm": -2, "id": "g1"})
    service.wait_idle(WAIT)

    assert actions.calls == [("grab", "cup", (0.30, -0.02))]
    assert done(sent, "g1")[0]["result"] == "picked"


def test_grab_without_position_still_asks_arm():
    service, actions, _ = make()

    service.handle({"cmd": "grab", "target": "remote", "id": "g2"})
    service.wait_idle(WAIT)

    assert actions.calls == [("grab", "remote", None)]


def test_grab_failure_carries_reason_and_retry():
    actions = FakeActions(grab_result=GrabResult(False, "out_of_reach", True))
    service, _, sent = make(actions)

    service.handle({"cmd": "grab", "target": "cup", "id": "g3"})
    service.wait_idle(WAIT)

    answer = done(sent, "g3")[0]
    assert answer["result"] == "failed"
    assert answer["reason"] == "out_of_reach"
    assert answer["retry"] is True


def test_grab_needs_target():
    service, actions, sent = make()

    service.handle({"cmd": "grab", "id": "g4"})

    assert actions.calls == []
    assert done(sent, "g4")[0]["reason"] == "bad_command"


@pytest.mark.parametrize(("released", "result"), [(True, "released"), (False, "holding")])
def test_release_answers_released_or_holding(released, result):
    service, actions, sent = make(FakeActions(released=released), release_wait_s=10.0)

    service.handle({"cmd": "release", "id": "r1"})
    service.wait_idle(WAIT)

    assert actions.calls == [("release", 10.0)]
    assert done(sent, "r1")[0]["result"] == result


def test_only_one_action_at_a_time():
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)

    service.handle({"cmd": "pose", "name": "fold", "id": "p1"})

    assert done(sent, "p1")[0]["reason"] == "busy"
    assert ("pose", "fold") not in actions.calls
    service.handle({"cmd": "stop", "id": "s1"})
    service.wait_idle(WAIT)


def test_stop_wins_immediately_and_ends_running_action():
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)

    service.handle({"cmd": "stop", "id": "s1"})

    assert ("stop",) in actions.calls  # 동작이 끝나기를 기다리지 않고 바로
    assert done(sent, "s1")[0]["result"] == "stopped"
    assert service.wait_idle(WAIT)
    assert done(sent, "g1")[0]["result"] == "stopped"
    assert service.should_quit()


def test_new_action_after_stop_runs_normally():
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    assert actions.started.wait(WAIT)
    service.handle({"cmd": "stop"})
    service.wait_idle(WAIT)
    actions.hold = False

    service.handle({"cmd": "pose", "name": "fold", "id": "p2"})
    service.wait_idle(WAIT)

    assert not service.should_quit()
    assert done(sent, "p2")[0]["result"] == "pose_ok"


def test_camera_on_off_works_even_while_busy():
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    assert actions.started.wait(WAIT)

    service.handle({"cmd": "camera", "on": True, "id": "c1"})
    service.handle({"cmd": "camera", "on": False, "id": "c2"})

    assert ("camera", True) in actions.calls and ("camera", False) in actions.calls
    assert done(sent, "c1")[0]["result"] == "camera_on"
    assert done(sent, "c2")[0]["result"] == "camera_off"
    service.handle({"cmd": "stop"})
    service.wait_idle(WAIT)


def test_camera_needs_bool_and_reports_errors():
    service, _, sent = make()

    service.handle({"cmd": "camera", "on": "yes", "id": "c1"})
    service.handle({"cmd": "camera", "on": True, "id": "c2"})

    assert done(sent, "c1")[0]["reason"] == "bad_command"
    assert done(sent, "c2")[0]["result"] == "camera_on"


def test_heartbeat_says_ready_when_idle_and_working_while_busy():
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)

    service.heartbeat()
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)
    service.heartbeat()

    assert sent[0] == {"id": None, "state": "ready", "ts": 1000}
    assert sent[-1] == {"id": "g1", "state": "working", "ts": 1000, "step": "grab"}
    service.handle({"cmd": "stop"})
    service.wait_idle(WAIT)


def test_arm_error_is_reported_and_service_keeps_running():
    class Broken(FakeActions):
        def pose(self, name):
            raise RuntimeError("servo timeout")

    service, _, sent = make(Broken())

    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    service.wait_idle(WAIT)

    assert done(sent, "p1")[0]["reason"] == "error"
    assert not service.busy


def test_unknown_command_is_refused():
    service, actions, sent = make()

    service.handle({"cmd": "dance", "id": "x1"})

    assert actions.calls == []
    assert done(sent, "x1")[0]["reason"] == "bad_command"


def test_heartbeat_must_be_positive():
    with pytest.raises(ValueError):
        ArmService(FakeActions(), lambda _m: None, heartbeat_s=0)


def test_tilt_with_limit():
    service, actions, sent = make()

    service.handle({"cmd": "tilt", "deg": 15, "id": "t1"})
    service.wait_idle(WAIT)
    service.handle({"cmd": "tilt", "deg": 60, "id": "t2"})
    service.handle({"cmd": "tilt", "id": "t3"})

    assert actions.calls == [("tilt", 15.0)]
    assert done(sent, "t1")[0]["result"] == "pose_ok"
    assert done(sent, "t2")[0]["reason"] == "bad_command"
    assert done(sent, "t3")[0]["reason"] == "bad_command"


def test_twist_with_limit():
    service, actions, sent = make()

    service.handle({"cmd": "twist", "deg": -10, "id": "w1"})
    service.wait_idle(WAIT)
    service.handle({"cmd": "twist", "deg": 90, "id": "w2"})

    assert actions.calls == [("twist", -10.0)]
    assert done(sent, "w1")[0]["msg"] == "손목 비틀기 -10°"
    assert done(sent, "w2")[0]["reason"] == "bad_command"


def test_twist_goal_stops_at_absolute_limit():
    # 가운데 2000, 한계 ±1000칸. +45°(약 512칸)씩 여러 번 보내도 3000에서 멈춘다 (#183)
    now = 2000
    for _ in range(8):
        now = twist_goal(now, 512, center=2000, limit=1000)
    assert now == 3000
    assert twist_goal(2000, -1500, center=2000, limit=1000) == 1000  # 반대쪽도
    assert twist_goal(2000, 300, center=2000, limit=1000) == 2300  # 칸 안은 그대로


def test_twist_goal_outside_window_only_moves_back():
    # 손으로 돌려 이미 칸 밖(3200)이면: 더 멀어지는 건 제자리, 가운데 쪽은 그대로 간다
    assert twist_goal(3200, 100, center=2000, limit=1000) == 3200
    assert twist_goal(3200, -100, center=2000, limit=1000) == 3100
    assert twist_goal(800, -50, center=2000, limit=1000) == 800


def test_pan_keeps_pose_and_has_limit():
    service, actions, sent = make()

    service.handle({"cmd": "pan", "pan_deg": 60, "id": "n1"})
    service.wait_idle(WAIT)
    service.handle({"cmd": "pan", "pan_deg": -61, "id": "n2"})

    assert actions.calls == [("pan", 60.0)]
    assert done(sent, "n1")[0]["msg"] == "받침 +60°"
    assert done(sent, "n2")[0]["reason"] == "bad_command"


def test_synced_speeds_make_all_joints_arrive_together():
    # high → 접기: 어깨 1087틱, 팔꿈치 2017틱, 손목 754틱
    speeds = synced_speeds({2: 1881, 3: 1212, 4: 3052}, {2: 794, 3: 3229, 4: 2298}, 300, 20)

    assert speeds[3] == 300  # 가장 많이 움직이는 팔꿈치가 기준 속도
    assert speeds == {2: round(300 * 1087 / 2017), 3: 300, 4: round(300 * 754 / 2017)}
    times = [d / speeds[s] for s, d in {2: 1087, 3: 2017, 4: 754}.items()]
    assert max(times) - min(times) < 0.05  # 거의 같은 때 도착


def test_synced_speeds_keep_minimum_and_handle_no_motion():
    speeds = synced_speeds({1: 2048, 3: 1000}, {1: 2049, 3: 3000, 5: 1131}, 250, 20)
    assert speeds == {1: 20, 3: 250, 5: 250}  # 1틱만 움직여도 0이 아니라 최소 속도
    assert synced_speeds({2: 100}, {2: 100}, 250, 20) == {2: 250}


def test_synced_speeds_need_positive_speeds():
    with pytest.raises(ValueError):
        synced_speeds({1: 0}, {1: 10}, 0, 20)
