"""팔 서비스 판단 시험 (#123). 진짜 팔 대신 가짜 ArmActions를 쓴다."""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_service import (  # noqa: E402
    BOW_BEATS,
    BOW_COUNT,
    BOW_DEG,
    DANCE_FRAMES_PER_BEAT,
    DANCE_LIMIT_DEG,
    DANCE_MAX_SPEED,
    DANCE_MOVES,
    DEFAULT_TIME_LIMITS_S,
    MAX_DANCE_TOTAL_BEATS,
    RELEASE_EXTRA_S,
    ArmService,
    DanceFrame,
    GrabResult,
    MeasureResult,
    PlaceResult,
    PoseNotReached,
    Stopped,
    dance_frames,
    pose_shortfall,
    synced_speeds,
    twist_goal,
)

WAIT = 2.0


class FakeActions:
    """부른 순서를 적어 두는 가짜 팔. hold=True면 stop이 올 때까지 동작이 끝나지 않는다."""

    def __init__(
        self, grab_result=None, released=True, hold=False, place_result=None, measure_result=None
    ):
        self.calls = []
        self.measure_result = measure_result or MeasureResult(
            True, angle=0.0, offset_cm=(1.0, -0.5)
        )
        self.place_result = place_result or PlaceResult(True)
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

    def dance(self, frames, frame_s):
        self.calls.append(("dance", len(frames), frame_s))
        self._work()

    def grab(self, target, car_xy_m):
        self.calls.append(("grab", target, car_xy_m))
        self._work()
        return self.grab_result

    def measure(self, target):
        self.calls.append(("measure", target))
        self._work()
        return self.measure_result

    def release(self, wait_s):
        self.calls.append(("release", wait_s))
        self._work()
        return self.released

    def place(self, where, side):
        self.calls.append(("place", where, side))
        self._work()
        return self.place_result

    def stop(self):
        self.calls.append(("stop",))
        self.stopped.set()

    def camera(self, on, exposure=None):
        if on == "broken":
            raise RuntimeError("no camera")
        self.calls.append(("camera", on) if exposure is None else ("camera", on, exposure))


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


def test_grab_failure_carries_reading():
    """#305 잡기 실패에 손목 카메라로 잰 값이 있으면 같이 싣는다 (차가 맞춰 서려고)"""
    actions = FakeActions(
        grab_result=GrabResult(False, "too_far", True, angle=-10.0, offset_cm=(5.1, 0.4))
    )
    service, _, sent = make(actions)

    service.handle({"cmd": "grab", "target": "remote", "id": "g5"})
    service.wait_idle(WAIT)

    answer = done(sent, "g5")[0]
    assert (answer["reason"], answer["angle"], answer["offset_cm"]) == (
        "too_far",
        -10.0,
        [5.1, 0.4],
    )


def test_grab_failure_without_reading_has_no_keys():
    """못 잰 값은 키를 뺀다 (0이나 null로 보내면 차가 잰 값으로 오해)"""
    actions = FakeActions(grab_result=GrabResult(False, "not_seen", True, angle=12.5))
    service, _, sent = make(actions)

    service.handle({"cmd": "grab", "target": "remote", "id": "g6"})
    service.wait_idle(WAIT)

    answer = done(sent, "g6")[0]
    assert answer["angle"] == 12.5 and "offset_cm" not in answer


def test_measure_reports_reading():
    service, actions, sent = make()

    service.handle({"cmd": "measure", "target": "remote", "id": "m1"})
    service.wait_idle(WAIT)

    assert actions.calls == [("measure", "remote")]
    answer = done(sent, "m1")[0]
    assert (answer["result"], answer["angle"], answer["offset_cm"]) == (
        "measured",
        0.0,
        [1.0, -0.5],
    )


def test_measure_failure_has_reason_and_no_reading():
    service, _, sent = make(FakeActions(measure_result=MeasureResult(False, "not_seen")))

    service.handle({"cmd": "measure", "target": "remote", "id": "m2"})
    service.wait_idle(WAIT)

    answer = done(sent, "m2")[0]
    assert (answer["result"], answer["reason"]) == ("failed", "not_seen")
    assert "angle" not in answer and "offset_cm" not in answer


def test_measure_needs_target():
    service, actions, sent = make()

    service.handle({"cmd": "measure", "id": "m3"})

    assert actions.calls == []
    assert done(sent, "m3")[0]["reason"] == "bad_command"


def test_measure_has_time_limit():
    assert DEFAULT_TIME_LIMITS_S["measure"] == 60.0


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
    assert service.wait_camera(WAIT)

    assert ("camera", True) in actions.calls and ("camera", False) in actions.calls
    assert done(sent, "c1")[0]["result"] == "camera_on"
    assert done(sent, "c2")[0]["result"] == "camera_off"
    service.handle({"cmd": "stop"})
    service.wait_idle(WAIT)


def test_camera_needs_bool_and_reports_errors():
    service, _, sent = make()

    service.handle({"cmd": "camera", "on": "yes", "id": "c1"})
    service.handle({"cmd": "camera", "on": True, "id": "c2"})
    assert service.wait_camera(WAIT)

    assert done(sent, "c1")[0]["reason"] == "bad_command"
    assert done(sent, "c2")[0]["result"] == "camera_on"


class SlowCamera(FakeActions):
    """카메라 열기가 오래 걸리는 가짜 팔 (release 신호가 올 때까지 camera가 안 끝남)"""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.release_camera = threading.Event()
        self.camera_started = threading.Event()

    def camera(self, on, exposure=None):
        self.camera_started.set()
        self.release_camera.wait(WAIT)
        self.calls.append(("camera", on))


def test_slow_camera_does_not_hold_up_stop():
    # 카메라를 켜는 동안에도 MQTT 스레드는 바로 돌아와 stop을 처리해야 한다 (#219)
    actions = SlowCamera(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    assert actions.started.wait(WAIT)

    service.handle({"cmd": "camera", "on": True, "id": "c1"})  # 기다리지 않고 바로 돌아옴
    assert actions.camera_started.wait(WAIT)
    service.handle({"cmd": "stop", "id": "s1"})

    assert done(sent, "s1")[0]["result"] == "stopped"  # 카메라가 아직 안 끝났는데도 멈춤
    assert done(sent, "c1") == []
    actions.release_camera.set()
    assert service.wait_camera(WAIT)
    assert done(sent, "c1")[0]["result"] == "camera_on"
    assert service.wait_idle(WAIT)


def test_camera_jobs_keep_their_order_and_report_errors():
    actions = SlowCamera()
    actions.release_camera.set()
    service, _, sent = make(actions)

    service.handle({"cmd": "camera", "on": True, "id": "c1"})
    service.handle({"cmd": "camera", "on": False, "id": "c2"})
    service.handle({"cmd": "camera", "on": True, "id": "c3"})
    assert service.wait_camera(WAIT)

    assert actions.calls == [("camera", True), ("camera", False), ("camera", True)]
    assert [m["id"] for m in sent if m["state"] == "done"] == ["c1", "c2", "c3"]


def test_camera_error_is_reported_from_the_camera_worker():
    class Broken(FakeActions):
        def camera(self, on, exposure=None):
            raise RuntimeError("no camera")

    service, _, sent = make(Broken())
    service.handle({"cmd": "camera", "on": True, "id": "c1"})
    assert service.wait_camera(WAIT)

    assert done(sent, "c1")[0]["reason"] == "camera_error"


def test_camera_passes_fixed_exposure_for_beacon_search():
    """빛 찾기는 노출을 5ms(50)로 고정하고 auto로 되돌린다 (#208).

    노출이 없는 켜기(상황판이 몇 초마다 보냄)는 None으로 넘겨 지금 노출을 그대로 둔다.
    """
    actions = FakeActions()
    service, _, sent = make(actions)

    service.handle({"cmd": "camera", "on": True, "exposure": 50, "id": "c1"})
    service.handle({"cmd": "camera", "on": True, "id": "dashboard"})
    service.handle({"cmd": "camera", "on": True, "exposure": "auto", "id": "c3"})
    assert service.wait_camera(WAIT)

    assert actions.calls == [("camera", True, 50), ("camera", True), ("camera", True, "auto")]
    assert done(sent, "c1")[0]["result"] == "camera_on"
    assert done(sent, "c3")[0]["result"] == "camera_on"


@pytest.mark.parametrize("bad", [0, 5001, 2.5, "50", "AUTO", True])
def test_camera_rejects_strange_exposure(bad):
    actions = FakeActions()
    service, _, sent = make(actions)

    service.handle({"cmd": "camera", "on": True, "exposure": bad, "id": "c1"})
    assert service.wait_camera(WAIT)

    assert done(sent, "c1")[0]["reason"] == "bad_command"
    assert actions.calls == []


def test_camera_off_ignores_exposure():
    actions = FakeActions()
    service, _, _ = make(actions)

    service.handle({"cmd": "camera", "on": False, "exposure": 50, "id": "c1"})
    assert service.wait_camera(WAIT)

    assert actions.calls == [("camera", False)]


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


def test_no_working_after_done_when_heartbeat_races_the_end():
    """살아 있음 신호(heartbeat)가 '동작 중'을 읽은 직후 동작이 끝나도, done 뒤에 working이 가면 안 된다.
    가면 차(#122 ArmHandoff)가 다시 '잡는 중'으로 잠겼다가 5초 뒤 '팔 응답 없음'으로 멈춘다."""
    hb_thread_name = "heartbeat-race"
    in_heartbeat = threading.Event()
    done_sent = threading.Event()
    sent = []

    def clock():
        # heartbeat 스레드가 working 을 보내려는 순간에 잠깐 붙잡아, 그 사이 동작이 끝나게 만든다
        if threading.current_thread().name == hb_thread_name:
            in_heartbeat.set()
            done_sent.wait(0.5)  # 고친 코드에서는 done 이 기다려 주므로 0.5초 뒤 그냥 지나감
        return 1.0

    def publish(message):
        sent.append(message)
        if message["state"] == "done":
            done_sent.set()

    actions = FakeActions(hold=True)
    service = ArmService(actions, publish, clock=clock, log=lambda _msg: None)
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)

    beat = threading.Thread(target=service.heartbeat, name=hb_thread_name)
    beat.start()
    assert in_heartbeat.wait(WAIT)  # heartbeat 가 '동작 중'을 읽고 보내기 직전
    actions.hold = False
    actions.stopped.set()  # 가짜 팔 동작을 끝낸다 (서비스에는 stop 명령이 가지 않음)
    assert service.wait_idle(WAIT)
    beat.join(WAIT)

    states = [m["state"] for m in sent if m["id"] == "g1"]
    assert states[-1] == "done", states


# ---------- 시간 제한 ----------


def test_time_limit_stops_arm_and_answers_failed_timeout():
    """동작이 최대 시간을 넘기면 stop과 똑같이 팔을 바로 멈추고 failed(timeout)로 한 번만 답한다."""
    actions = FakeActions(hold=True)  # stop이 올 때까지 끝나지 않는 동작
    service, _, sent = make(actions, time_limits_s={"grab": 0.2})

    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert service.wait_idle(WAIT)

    assert ("stop",) in actions.calls
    answers = done(sent, "g1")
    assert len(answers) == 1  # 동작이 Stopped로 끝나도 stopped를 또 보내지 않음
    assert answers[0]["result"] == "failed"
    assert answers[0]["reason"] == "timeout"
    assert answers[0]["retry"] is False
    assert sent[-1]["state"] == "done"


@pytest.mark.parametrize("raises", [True, False])
def test_time_limit_blocks_movement_until_stop_is_confirmed(raises):
    class FailingStopActions(FakeActions):
        def stop(self):
            super().stop()
            if self.calls.count(("stop",)) == 1:
                if raises:
                    raise RuntimeError("servo stop I/O failed")
                return False
            return True

    actions = FailingStopActions(hold=True)
    sent, logs = [], []
    service = ArmService(actions, sent.append, log=logs.append, time_limits_s={"grab": 0.2})

    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)
    assert service.wait_idle(WAIT)

    assert actions.calls.count(("stop",)) == 1
    answers = done(sent, "g1")
    assert len(answers) == 1
    assert answers[0]["result"] == "failed"
    assert answers[0]["reason"] == "timeout"
    assert answers[0]["retry"] is False
    assert "정지를 확인하지 못했어요" in answers[0]["msg"]
    assert any("servo stop I/O failed" in line for line in logs) is raises

    service.handle({"cmd": "pose", "name": "look", "id": "blocked"})
    assert done(sent, "blocked")[0]["reason"] == "stop_unconfirmed"
    service.handle({"cmd": "stop", "id": "recover"})
    assert done(sent, "recover")[0]["result"] == "stopped"
    actions.hold = False
    service.handle({"cmd": "pose", "name": "look", "id": "next"})
    assert service.wait_idle(WAIT)
    assert done(sent, "next")[0]["result"] == "pose_ok"


def test_time_limit_answers_while_stop_is_blocked():
    in_stop = threading.Event()
    release_stop = threading.Event()
    timeout_sent = threading.Event()
    worker_done = threading.Event()

    class BlockingStopActions(FakeActions):
        def grab(self, target, car_xy_m):
            try:
                return super().grab(target, car_xy_m)
            finally:
                worker_done.set()

        def stop(self):
            super().stop()
            in_stop.set()
            release_stop.wait(WAIT * 2)

    actions = BlockingStopActions(hold=True)
    sent = []

    def publish(msg):
        sent.append(msg)
        if msg.get("reason") == "timeout":
            timeout_sent.set()

    service = ArmService(actions, publish, time_limits_s={"grab": 0.2})
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    try:
        assert in_stop.wait(WAIT)
        assert worker_done.wait(WAIT)
        assert timeout_sent.wait(WAIT)
        service.handle({"cmd": "pose", "name": "look", "id": "blocked"})
        assert done(sent, "blocked")[0]["reason"] == "busy"
        service.handle({"cmd": "stop", "id": "duplicate"})
        assert done(sent, "duplicate")[0]["reason"] == "stop_unconfirmed"
        assert actions.calls.count(("stop",)) == 1
        before = len(sent)
        service.heartbeat()
        assert len(sent) == before
    finally:
        release_stop.set()

    assert service.wait_idle(WAIT)
    assert len(done(sent, "g1")) == 1
    actions.hold = False
    service.handle({"cmd": "pose", "name": "look", "id": "next"})
    assert service.wait_idle(WAIT)
    assert done(sent, "next")[0]["result"] == "pose_ok"


def test_time_limit_answers_if_stop_thread_cannot_start(monkeypatch):
    start_thread = threading.Thread.start

    def fail_stop_thread_start(thread):
        if thread.name == "arm-timeout-stop":
            raise RuntimeError("cannot start stop thread")
        start_thread(thread)

    monkeypatch.setattr(threading.Thread, "start", fail_stop_thread_start)
    actions = FakeActions(hold=True)
    sent, logs = [], []
    timeout_sent = threading.Event()

    def publish(msg):
        sent.append(msg)
        if msg.get("reason") == "timeout":
            timeout_sent.set()

    service = ArmService(actions, publish, log=logs.append, time_limits_s={"grab": 0.2})
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    try:
        assert timeout_sent.wait(WAIT)
        assert ("stop",) not in actions.calls
    finally:
        actions.stopped.set()
    assert service.wait_idle(WAIT)
    assert len(done(sent, "g1")) == 1
    assert any("cannot start stop thread" in line for line in logs)
    service.handle({"cmd": "pose", "name": "look", "id": "blocked"})
    assert done(sent, "blocked")[0]["reason"] == "stop_unconfirmed"
    service.handle({"cmd": "stop", "id": "recover"})
    assert done(sent, "recover")[0]["result"] == "stopped"


def test_time_limit_answers_even_if_arm_never_returns():
    """팔 쪽이 stop도 못 듣고 멈춰 버려도 done은 바로 나가고, 그 뒤 working은 가지 않는다.
    동작이 실제로 끝나기 전까지 새 동작은 busy로 거절한다 (팔 보드를 둘이 쓰지 않게)."""
    stuck = threading.Event()

    class StuckActions(FakeActions):
        def grab(self, target, car_xy_m):
            self.started.set()
            stuck.wait(WAIT)  # stop을 들어도 안 끝남
            return GrabResult(True)

    actions = StuckActions()
    service, _, sent = make(actions, time_limits_s={"grab": 0.2})
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)

    deadline = threading.Event()
    deadline.wait(0.5)  # 시간 제한(0.2초)이 지나도록
    assert done(sent, "g1")[0]["reason"] == "timeout"
    assert service.busy
    before = len(sent)
    service.heartbeat()
    assert len(sent) == before  # working도 ready도 아님 (끝은 이미 알렸고, 아직 쉬는 것도 아님)
    service.handle({"cmd": "pose", "name": "fold", "id": "p1"})
    assert done(sent, "p1")[0]["reason"] == "busy"

    stuck.set()
    assert service.wait_idle(WAIT)
    assert len(done(sent, "g1")) == 1  # 늦게 끝나도 picked를 또 보내지 않음
    service.heartbeat()
    assert sent[-1]["state"] == "ready"


def test_fast_action_is_not_timed_out_later():
    service, _, sent = make(time_limits_s={"pose": 0.2})

    service.handle({"cmd": "pose", "name": "look", "id": "p1"})
    assert service.wait_idle(WAIT)
    threading.Event().wait(0.4)  # 시간 제한이 지나도

    assert [m["result"] for m in done(sent, "p1")] == ["pose_ok"]


def test_no_working_after_stop():
    """stop의 done 뒤로 working이 가면 차가 다시 잠긴다 → 멈추는 중엔 working을 보내지 않는다."""
    actions = FakeActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)
    actions.hold = False  # stop을 들어도 잠깐 더 걸리는 동작처럼

    service.handle({"cmd": "stop", "id": "s1"})
    service.heartbeat()

    assert [m["state"] for m in sent].count("working") == 1  # 처음 시작 때 한 번뿐
    service.wait_idle(WAIT)


def test_release_limit_is_longer_than_waiting_for_person():
    service, _, _ = make(release_wait_s=10.0)

    assert service.time_limit("release") == 10.0 + RELEASE_EXTRA_S
    assert service.time_limit("release") > 10.0
    assert service.time_limit("grab") == DEFAULT_TIME_LIMITS_S["grab"]


def test_time_limits_must_be_positive():
    with pytest.raises(ValueError):
        ArmService(FakeActions(), lambda _m: None, time_limits_s={"grab": 0})


# ---------- place (낙상 신호 때 든 물건 내려놓기, 2026-12-09 팀원과 합의) ----------


@pytest.mark.parametrize(
    ("command", "call"),
    [
        ({"where": "back"}, ("place", "back", None)),
        ({"where": "back", "dir": "left"}, ("place", "back", None)),  # back 에서 dir 은 무시
        ({"where": "side", "dir": "right"}, ("place", "side", "right")),
    ],
)
def test_place_runs_and_answers_placed(command, call):
    service, actions, sent = make()

    service.handle({"cmd": "place", "id": "pl1", **command})
    assert service.wait_idle(WAIT)

    assert actions.calls == [call]
    assert sent[0]["state"] == "working" and sent[0]["step"] == "place"
    answer = done(sent, "pl1")[0]
    assert answer["result"] == "placed"
    assert answer["held"] is True
    assert answer["folded"] is True


def test_place_that_could_not_fold_is_still_placed():
    """놓은 뒤 접기만 실패하면 placed + folded false (차가 다시 놓으라고 하지 않게)"""
    service, _, sent = make(FakeActions(place_result=PlaceResult(True, folded=False)))

    service.handle({"cmd": "place", "where": "back", "id": "pl6"})
    service.wait_idle(WAIT)

    answer = done(sent, "pl6")[0]
    assert answer["result"] == "placed"
    assert answer["folded"] is False


def test_place_when_not_holding_is_placed_at_once():
    service, _, sent = make(FakeActions(place_result=PlaceResult(False, held=False)))

    service.handle({"cmd": "place", "where": "side", "dir": "left", "id": "pl2"})
    service.wait_idle(WAIT)

    answer = done(sent, "pl2")[0]
    assert answer["result"] == "placed"
    assert answer["held"] is False


@pytest.mark.parametrize("reason", ["no_spot", "blocked", "out_of_reach", "release_stuck"])
def test_place_failure_gives_reason(reason):
    service, _, sent = make(FakeActions(place_result=PlaceResult(False, reason)))

    service.handle({"cmd": "place", "where": "back", "id": "pl3"})
    service.wait_idle(WAIT)

    answer = done(sent, "pl3")[0]
    assert answer["result"] == "failed"
    assert answer["reason"] == reason


@pytest.mark.parametrize(
    "command",
    [{}, {"where": "front"}, {"where": "side"}, {"where": "side", "dir": "up"}],
)
def test_bad_place_is_refused_without_moving(command):
    service, actions, sent = make()

    service.handle({"cmd": "place", "id": "pl4", **command})

    assert actions.calls == []
    assert done(sent, "pl4")[0]["reason"] == "bad_command"


def test_stop_during_place_answers_stopped():
    service, actions, sent = make(FakeActions(hold=True))

    service.handle({"cmd": "place", "where": "back", "id": "pl5"})
    assert actions.started.wait(WAIT)
    service.handle({"cmd": "stop", "id": "s1"})
    service.wait_idle(WAIT)

    assert done(sent, "pl5")[0]["result"] == "stopped"


def test_place_has_its_own_time_limit():
    service, _, _ = make()

    assert DEFAULT_TIME_LIMITS_S["place"] == 20.0  # 실물 가장 느린 16.2초 + 여유
    assert service.time_limit("place") == 20.0


def test_person_stop_that_cannot_confirm_answers_failed_and_retries_the_board():
    # 사람이 보낸 stop도 멈춤을 확인 못 하면 stopped가 아니라 failed(stop_unconfirmed)이고,
    # 그 상태에서 다시 온 stop은 동작이 아직 살아 있어도 팔 보드에 멈춤을 다시 보낸다 (#263)
    class StuckActions(FakeActions):
        def stop(self):
            self.calls.append(("stop",))
            if self.calls.count(("stop",)) == 1:
                return False  # 작업이 그만두지 않음
            self.stopped.set()
            return True

    actions = StuckActions(hold=True)
    service, _, sent = make(actions)
    service.handle({"cmd": "grab", "target": "cup", "id": "g1"})
    assert actions.started.wait(WAIT)

    service.handle({"cmd": "stop", "id": "s1"})
    first = done(sent, "s1")[0]
    assert (first["result"], first["reason"]) == ("failed", "stop_unconfirmed")

    service.handle({"cmd": "pose", "name": "look", "id": "blocked"})
    assert done(sent, "blocked")[0]["reason"] == "stop_unconfirmed"

    service.handle({"cmd": "stop", "id": "s2"})
    assert actions.calls.count(("stop",)) == 2  # 다시 보냄
    assert done(sent, "s2")[0]["result"] == "stopped"
    assert service.wait_idle(WAIT)


def test_pose_that_cannot_reach_answers_not_reached():
    class BlockedActions(FakeActions):
        def pose(self, name):
            super().pose(name)
            raise PoseNotReached(f"{name} 관절 2 15.0° 모자람")

    service, _, sent = make(BlockedActions())
    service.handle({"cmd": "pose", "name": "fold", "id": "p1"})
    assert service.wait_idle(WAIT)

    answer = done(sent, "p1")[0]
    assert (answer["result"], answer["reason"]) == ("failed", "not_reached")


def test_pose_shortfall_finds_the_worst_joint_in_degrees():
    goals = {1: 2048, 2: 1000, 3: 3000}
    positions = {1: 2048, 2: 1000 + round(12 * 4096 / 360), 3: 2990}
    sid, diff = pose_shortfall(goals, positions)
    assert sid == 2
    assert diff == pytest.approx(12, abs=0.1)


def test_pose_shortfall_treats_unread_joint_as_not_reached():
    sid, diff = pose_shortfall({1: 2048, 4: 2000}, {1: 2048, 4: None})
    assert sid == 4
    assert diff == float("inf")


def test_camera_worker_survives_a_publish_error():
    # 답 보내기가 한 번 오류를 내도 카메라 일꾼은 살아서 다음 요청을 한다 (#263)
    calls = {"n": 0}
    sent = []

    def flaky_publish(msg):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("publish failed")
        sent.append(msg)

    actions = FakeActions()
    service = ArmService(actions, flaky_publish, log=lambda _msg: None)
    service.handle({"cmd": "camera", "on": True, "id": "c1"})
    service.handle({"cmd": "camera", "on": False, "id": "c2"})

    assert service.wait_camera(WAIT)
    assert done(sent, "c2")[0]["result"] == "camera_off"


# ---------- 재롱 팔 춤 (#252) ----------


def test_dance_runs_frames_at_the_beat_and_answers():
    service, actions, sent = make()
    service.handle({"cmd": "dance", "moves": ["hello", "wave"], "bpm": 150, "beats": 8, "id": "d1"})
    assert service.wait_idle(WAIT)
    # 2동작 × 8박 × 4칸 + 끝(처음 자세) 1칸, 한 칸 = 0.4초 / 4
    assert actions.calls == [("dance", 2 * 8 * DANCE_FRAMES_PER_BEAT + 1, pytest.approx(0.1))]
    assert done(sent, "d1")[0]["result"] == "dance_ok"


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"moves": []},
        {"moves": "wave"},
        {"moves": ["moonwalk"]},
        {"moves": ["wave"] * 7},
        {"moves": ["wave"], "bpm": 300},
        {"moves": ["wave"], "bpm": True},
        {"moves": ["wave"], "beats": 12},
        {"moves": ["wave"], "beats": 40},
        {"moves": ["wave"], "beats": 8.0},
        {"moves": ["wave", "groove", "hello"], "beats": 32},  # 96박: 너무 김
    ],
)
def test_bad_dance_is_refused(bad):
    service, actions, sent = make()
    service.handle({"cmd": "dance", "id": "d", **bad})
    assert actions.calls == []
    assert done(sent, "d")[0]["reason"] == "bad_command"


def test_dance_has_its_own_time_limit():
    # 가장 긴 춤(64박)을 가장 느린 박(60BPM)으로 해도 시간 한계 안
    assert DEFAULT_TIME_LIMITS_S["dance"] > MAX_DANCE_TOTAL_BEATS * 60 / 60


def test_dance_can_be_stopped():
    service, actions, sent = make(FakeActions(hold=True))
    service.handle({"cmd": "dance", "moves": ["groove"], "id": "d"})
    assert actions.started.wait(WAIT)
    service.handle({"cmd": "stop", "id": "s"})
    assert service.wait_idle(WAIT)
    assert done(sent, "s")[0]["result"] == "stopped"


@pytest.mark.parametrize("move", DANCE_MOVES)
def test_every_dance_starts_and_ends_at_the_start_pose(move):
    frames = dance_frames([move], 8)
    assert frames[0] == DanceFrame() and frames[-1] == DanceFrame()


def test_dance_stays_inside_joint_limits():
    for f in dance_frames(list(DANCE_MOVES), 32):
        for key, lim in DANCE_LIMIT_DEG.items():
            assert abs(getattr(f, key)) <= lim
    assert DANCE_LIMIT_DEG["pan"] <= 60  # 팔 서비스 받침 한계 (MAX_PAN_DEG) 안


def test_hello_bows_facing_front():
    # 2026-12-11 사용자 결정: 인사는 좌우가 아니라 앞을 보고.
    # 2026-12-15: 손목 흔들기는 도리도리처럼 보여서 꾸벅(고개 숙임)으로 확실하게
    frames = dance_frames(["hello"], 8)
    assert all(f.pan == 0 and f.twist == 0 and f.elbow == 0 for f in frames)
    assert all(f.tilt <= 0 for f in frames)  # 숙이기만 (위로 들지 않음)
    assert min(f.tilt for f in frames) == -BOW_DEG


def test_hello_bows_twice_quickly_like_the_first_show():
    # 2026-12-15 실물 본 사용자: 1박 숙이고 2박 멈추고 2박 드는 인사는 느려서 인사처럼 안 보임
    # → 처음 판처럼 꾸벅꾸벅 두 번. 한 번은 2박 (반 박 숙임, 반 박 멈춤, 1박 듦), 그 뒤 가만히
    # #333 (2026-12-17 사용자): 2박에 한 번도 느리고 한 번만 꾸벅이는 것처럼 보임 → 1.5박에 한 번,
    # 들고 나서 다음 숙이기 전에 고개 든 칸을 두어 두 번이 따로 보이게
    tilts = [f.tilt for f in dance_frames(["hello"], 8)]
    bottoms = [i for i, t in enumerate(tilts) if t == -BOW_DEG]
    groups = [i for i in bottoms if i - 1 not in bottoms]  # 가장 깊이 숙인 덩어리마다 첫 칸
    assert len(groups) == BOW_COUNT == 2
    beat = DANCE_FRAMES_PER_BEAT
    assert groups[0] <= beat // 2  # 반 박 만에 다 숙임
    gap = groups[1] - groups[0]
    assert gap == round(BOW_BEATS * beat) and BOW_BEATS < 2  # 2박보다 빠르게 한 번씩
    # 두 꾸벅 사이에 고개를 다 든 칸이 있다 (들기와 다음 숙이기가 붙지 않음)
    assert any(t == 0 for t in tilts[groups[0] : groups[1]])
    assert all(t == 0 for t in tilts[round(BOW_COUNT * BOW_BEATS * beat) :])  # 끝나면 가만히


def test_dance_moves_are_big():
    # 2026-12-15 사용자: 부드러움은 그대로, 동작은 더 크게 (받침 30° 넘게, 손목 30° 넘게)
    def reach(move, key):
        return max(abs(getattr(f, key)) for f in dance_frames([move], 8))

    assert reach("groove", "pan") > 30
    assert reach("wave", "tilt") > 30 and reach("wave", "twist") > 30
    assert reach("hello", "tilt") >= 30


def test_dance_speed_fits_the_servo_caps_at_150_bpm():
    # 한 칸(0.1초) 사이 움직일 양 → 서보 속도(틱/초)가 관절마다 정한 상한 안 (그래야 박자에 맞게 닿는다)
    frames = dance_frames(list(DANCE_MOVES), 8)
    frame_s = 60 / 150 / DANCE_FRAMES_PER_BEAT
    for key, cap in DANCE_MAX_SPEED.items():
        vals = [getattr(f, key) for f in frames]
        fastest = max(abs(b - a) for a, b in zip(vals, vals[1:], strict=False)) / frame_s
        assert fastest * 4096 / 360 <= cap, key


def test_dance_keeps_moving_without_stops():
    # 팔이 서지 않고 흐른다: 동작 한가운데에서는 이웃한 칸이 같은 자리가 아니다
    frames = dance_frames(["wave"], 8)
    middle = frames[4:-4]
    assert all(a != b for a, b in zip(middle, middle[1:], strict=False))
