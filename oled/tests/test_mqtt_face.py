"""mqtt_face 테스트: MQTT 메시지 → 사건 → 화면 모델. 실제 방송국·화면은 쓰지 않는다."""

import json
import threading

import pytest

from demo import protocol
from oled import face, mqtt_face
from oled.face import CAR_OFF, STATE_LOOKS, FaceModel
from oled.mqtt_face import apply, parse_message, run_screen, topics

CAR = "wo-pi"


def msg(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def test_status_message_uses_state_only():
    body = msg({"state": "moving", "msg": "가는 중"})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", "moving")


@pytest.mark.parametrize(
    "text",
    ["주인을 찾는 중이에요", "주인을 찾는 중이라 멈춤만 받아요", "집 마커를 찾으며 도는 중"],
)
def test_moving_while_searching_shows_searching(text):
    body = msg({"state": "moving", "msg": text})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", "searching")


@pytest.mark.parametrize(
    "obj",
    [
        {"state": "moving", "msg": "사용자에게 가는 중"},
        {"state": "moving", "msg": None},
        {"state": "moving"},
        {"state": "idle", "msg": "대기 중"},
        {"state": "idle", "msg": "멈췄어요"},  # 사람이 멈춤: 까닭 없음
        {"state": "checking", "msg": "앞이 막혀요"},  # 낙상 확인은 까닭으로 바꾸지 않는다
    ],
)
def test_other_messages_keep_state(obj):
    body = msg(obj)
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", obj["state"])


def test_home_arrival_becomes_docked():
    body = msg({"state": "arrived", "msg": "집에 도착했어요"})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", "docked")
    # 주인 앞 도착은 그대로 arrived
    body = msg({"state": "arrived", "msg": "주인 앞에 왔어요"})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", "arrived")


def test_same_format_as_car_node():
    payload = protocol.status("checking", "낙상 확인 중").encode("utf-8")
    assert parse_message(protocol.status_topic(CAR), payload, CAR) == ("state", "checking")


@pytest.mark.parametrize("online", [True, False])
def test_online_message(online):
    payload = protocol.online(online).encode("utf-8")
    assert parse_message(protocol.online_topic(CAR), payload, CAR) == ("online", online)


@pytest.mark.parametrize(
    "topic, payload",
    [
        (protocol.status_topic("other-car"), msg({"state": "moving"})),  # 다른 차
        (protocol.cmd_topic(CAR), msg({"go": "approach"})),  # cmd가 없는 명령
        (protocol.status_topic(CAR), b"{not json"),  # 깨진 JSON
        (protocol.status_topic(CAR), b"\xff\xfe"),  # 깨진 글자
        (protocol.status_topic(CAR), msg(["moving"])),  # dict가 아님
        (protocol.status_topic(CAR), msg({"state": 3})),  # state가 글자가 아님
        (protocol.online_topic(CAR), msg({"online": "yes"})),  # online 형식이 틀림
    ],
)
def test_ignored_messages(topic, payload):
    assert parse_message(topic, payload, CAR) is None


def test_subscribes_to_status_online_battery_and_arm():
    assert topics(CAR) == [
        (protocol.status_topic(CAR), 1),
        (protocol.online_topic(CAR), 1),
        (protocol.battery_topic(CAR), 0),
        (protocol.arm_cmd_topic(CAR), 1),
        (protocol.arm_status_topic(CAR), 1),
        (protocol.fall_topic(CAR), 1),
        (protocol.cmd_topic(CAR), 0),
    ]


def test_arm_release_and_stop_messages():
    arm_cmd = protocol.arm_cmd_topic(CAR)
    release = msg({"cmd": "release", "id": "fetch-3"})
    assert parse_message(arm_cmd, release, CAR) == ("handover", "fetch-3")
    assert parse_message(arm_cmd, msg({"cmd": "release"}), CAR) == ("handover", None)
    assert parse_message(arm_cmd, msg({"cmd": "stop"}), CAR) == ("arm_stop", None)
    camera = msg({"cmd": "camera", "on": True, "id": "dashboard"})
    assert parse_message(arm_cmd, camera, CAR) is None  # 다른 팔 명령은 안 본다
    assert parse_message(arm_cmd, b"{broken", CAR) is None


def test_arm_status_done_and_alive():
    arm_status = protocol.arm_status_topic(CAR)
    done = msg({"id": "fetch-3", "state": "done", "result": "released"})
    assert parse_message(arm_status, done, CAR) == ("arm_done", ("fetch-3", "released"))
    working = msg({"id": "fetch-3", "state": "working"})
    assert parse_message(arm_status, working, CAR) == ("arm_alive", None)
    assert parse_message(arm_status, msg({"state": "ready"}), CAR) == ("arm_alive", None)
    assert parse_message(arm_status, b"{broken", CAR) is None


def test_arm_messages_keep_arm_on():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state("idle")
    arm_status = protocol.arm_status_topic(CAR)
    now[0] = 9.0
    apply(model, parse_message(arm_status, msg({"state": "ready"}), CAR))
    now[0] = 18.0
    assert not model.arm_off()
    done = msg({"id": "x", "state": "done", "result": "pose_ok"})
    apply(model, parse_message(arm_status, done, CAR))  # 답도 켜져 있다는 소식
    now[0] = 27.0
    assert not model.arm_off()
    now[0] = 28.5
    assert model.look() is face.ARM_OFF


def test_handover_flow_through_messages():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    release = msg({"cmd": "release", "id": "r1"})
    apply(model, parse_message(protocol.arm_cmd_topic(CAR), release, CAR))
    now[0] = face.HANDOVER_ASK_AFTER_S
    assert model.look() is face.HANDOVER
    # 상황판 camera 답(다른 id)은 건네기를 끝내지 않는다
    camera_done = msg({"id": "dashboard", "state": "done", "result": "camera_on"})
    apply(model, parse_message(protocol.arm_status_topic(CAR), camera_done, CAR))
    assert model.look() is face.HANDOVER
    done = msg({"id": "r1", "state": "done", "result": "released"})
    apply(model, parse_message(protocol.arm_status_topic(CAR), done, CAR))
    assert model.look() is not face.HANDOVER


def test_battery_message():
    payload = protocol.battery(7820, 64).encode()
    assert parse_message(protocol.battery_topic(CAR), payload, CAR) == ("battery", 64)
    assert parse_message(protocol.battery_topic(CAR), b'{"percent":"x"}', CAR) is None
    assert parse_message(protocol.battery_topic("other"), payload, CAR) is None


def test_apply_battery():
    model = FaceModel()
    model.on_connected(True)
    apply(model, ("battery", 64))
    assert model.battery() == 64


def test_apply_updates_model():
    model = FaceModel()
    model.on_connected(True)
    apply(model, ("state", "arrived"))
    assert model.look() is STATE_LOOKS["arrived"]
    apply(model, None)  # 무시할 메시지
    assert model.look() is STATE_LOOKS["arrived"]
    apply(model, ("online", False))
    assert model.look() is CAR_OFF


class FakeScreen:
    def __init__(self, stop, limit):
        self.frames = []
        self._stop = stop
        self._limit = limit

    def show(self, frame):
        self.frames.append(frame)
        if len(self.frames) >= self._limit:
            self._stop.set()


def test_run_screen_until_stopped():
    model = FaceModel()
    model.on_connected(True)
    model.on_state("idle")
    stop = threading.Event()
    screen = FakeScreen(stop, limit=3)
    ticks = iter([0.0, 1.0, 1.0, 1.0])  # 시작 시각, 그다음 화면마다 1초
    run_screen(model, screen, stop, clock=lambda: next(ticks))
    assert len(screen.frames) == 3
    assert screen.frames[0].label_ko == "쉬는 중"


# ---------- #308 ----------


@pytest.mark.parametrize(
    ("obj", "reason"),
    [
        ({"state": "idle", "msg": "빛을 못 찾았어요. 다시 불러 주세요"}, "beacon_not_found"),
        ({"state": "idle", "msg": "주인을 놓쳐 멈췄어요"}, "lost_person"),
        ({"state": "stopped", "msg": "앞이 막혀 주인한테 못 갔어요"}, "obstacle"),
        ({"state": "stopped", "msg": "🚧 앞에 장애물이 있어 앞으로 못 가요"}, "obstacle"),
        ({"state": "idle", "msg": "🛑 강제 정지했어요"}, "estop"),
        ({"state": "idle", "msg": "폰과 연결이 끊겨 스스로 멈췄어요"}, "link_lost"),
        ({"state": "idle", "msg": "로봇카 와이파이가 끊겨 스스로 멈췄어요"}, "wifi_lost"),
        ({"state": "idle", "msg": "팔 응답이 없어 멈췄어요"}, "arm_no_reply"),
        ({"state": "idle", "msg": "집 마커를 놓쳐서 멈췄어요"}, "marker_not_found"),
        ({"state": "idle", "msg": "물건 위치를 놓쳐 멈췄어요"}, "lost_object"),
        ({"state": "idle", "msg": "시간이 다 돼 멈췄어요"}, "timeout"),
        # 차가 reason을 보내면 글자보다 먼저 쓴다 (#269)
        ({"state": "stopped", "msg": "멈췄어요", "reason": "estop", "retry": False}, "estop"),
        ({"state": "idle", "msg": "앞이 막혀", "reason": "grab_failed"}, "grab_failed"),
    ],
)
def test_stop_reason_from_reason_or_words(obj, reason):
    got = parse_message(protocol.status_topic(CAR), msg(obj), CAR)
    assert got == ("state", face.REASON_PREFIX + reason)


@pytest.mark.parametrize(
    "text",
    [
        "집으로 돌아가요",
        "일이 끝나서 집으로 돌아가요",
        "집 앞으로 가는 중",
        "마커를 보며 집에 다가가는 중",
    ],
)
def test_going_home_messages(text):
    got = parse_message(protocol.status_topic(CAR), msg({"state": "moving", "msg": text}), CAR)
    assert got == ("state", face.HOME_STATE)


def test_home_marker_search_is_searching():
    body = msg({"state": "moving", "msg": "집 마커를 찾으며 도는 중"})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", "searching")


def test_drive_status_and_speeds():
    body = msg({"state": "moving", "msg": "🎮 조종 중"})
    assert parse_message(protocol.status_topic(CAR), body, CAR) == ("state", face.DRIVING_STATE)
    cmd = protocol.cmd_topic(CAR)
    drive = msg({"cmd": "drive", "vx": 0.2, "vy": -0.1, "wz": 0, "source": "button"})
    assert parse_message(cmd, drive, CAR) == ("drive", (0.2, -0.1, 0.0))
    odd = msg({"cmd": "drive", "vx": "fast", "vy": None, "wz": True})
    assert parse_message(cmd, odd, CAR) == ("drive", (0.0, 0.0, 0.0))  # 이상한 값은 0
    assert parse_message(cmd, msg({"cmd": "approach"}), CAR) == ("command", "approach")
    assert parse_message(cmd, b"{broken", CAR) is None


def test_arm_grab_and_camera_messages():
    arm_cmd = protocol.arm_cmd_topic(CAR)
    grab = msg({"cmd": "grab", "target": "remote", "id": "g1"})
    assert parse_message(arm_cmd, grab, CAR) == ("grab", "g1")
    record = protocol.arm_camera(True).encode()
    assert parse_message(arm_cmd, record, CAR) == ("camera", True)
    beacon = protocol.arm_camera(True, protocol.ARM_BEACON_EXPOSURE).encode()
    assert parse_message(arm_cmd, beacon, CAR) is None  # 빛 찾기: 녹화 아님
    assert parse_message(arm_cmd, protocol.arm_camera(False).encode(), CAR) == ("camera", False)
    dashboard = msg({"cmd": "camera", "on": True, "id": "dashboard"})
    assert parse_message(arm_cmd, dashboard, CAR) is None


def test_fall_message():
    fall = protocol.fall_topic(CAR)
    body = msg({"event": "fall_suspected", "ts": 1, "impact_g": 3.1, "source": "sensor"})
    assert parse_message(fall, body, CAR) == ("fall", None)
    assert parse_message(fall, b"nope", CAR) is None


def test_recording_flow_through_messages():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    apply(model, ("online", True))
    fall = msg({"event": "fall_suspected", "ts": 1, "impact_g": 3.1, "source": "sensor"})
    apply(model, parse_message(protocol.fall_topic(CAR), fall, CAR))
    arm_cmd = protocol.arm_cmd_topic(CAR)
    apply(model, parse_message(arm_cmd, protocol.arm_camera(True).encode(), CAR))
    frame = model.frame(0.2)  # 녹화 중: ●는 뺐고(2026-12-17) 보호자 그림도 아니다
    assert frame.label_ko != "보호자가 보는 중"
    assert not any(s.xy == (4, 1, 11, 8) for s in frame.shapes)
    apply(model, parse_message(arm_cmd, protocol.arm_camera(False).encode(), CAR))
    assert model.frame(0.2) == frame


def test_commands_reach_the_model():
    cmd = protocol.cmd_topic(CAR)
    assert parse_message(cmd, msg({"cmd": "stop", "ts": None}), CAR) == ("command", "stop")
    grab = msg({"cmd": "grab", "target": "remote", "source": "button"})
    assert parse_message(cmd, grab, CAR) == ("command", "grab")
    model = FaceModel(clock=lambda: 0.0)
    model.on_connected(True)
    apply(model, ("online", True))
    apply(model, ("state", "moving"))
    apply(model, parse_message(cmd, msg({"cmd": "stop"}), CAR))
    apply(model, ("state", "idle"))
    assert model.look() is STATE_LOOKS["idle"]


def test_run_screen_checks_arm_usb_every_second():
    model = FaceModel()
    model.on_connected(True)
    model.on_online(True)
    model.on_state("idle")
    model.on_arm_alive()
    stop = threading.Event()
    screen = FakeScreen(stop, limit=4)
    ticks = iter([0.0, 0.0, 0.5, 1.0, 1.5])  # 시작, 화면마다
    calls = []

    def usb():
        calls.append(1)
        return False  # 뽑힘

    run_screen(model, screen, stop, clock=lambda: next(ticks), arm_usb=usb)
    assert len(calls) == 2  # 0초와 1초에만 본다
    assert screen.frames[-1].label_ko == "팔 꺼짐"


def test_arm_usb_present_finds_board(monkeypatch):
    monkeypatch.setattr(mqtt_face.sys, "platform", "linux")
    monkeypatch.setattr(mqtt_face.os.path, "exists", lambda path: False)
    monkeypatch.setattr(mqtt_face.glob, "glob", lambda pattern: [])
    assert mqtt_face.arm_usb_present("ABC") is False
    seen = []
    monkeypatch.setattr(mqtt_face.glob, "glob", lambda pattern: seen.append(pattern) or ["x"])
    assert mqtt_face.arm_usb_present("ABC") is True
    assert seen == ["/dev/serial/by-id/*_ABC-if*"]
    monkeypatch.setattr(mqtt_face.os.path, "exists", lambda path: path == "/dev/so_arm")
    assert mqtt_face.arm_usb_present("ABC") is True
    monkeypatch.setattr(mqtt_face.sys, "platform", "win32")
    assert mqtt_face.arm_usb_present("ABC") is None
