"""mqtt_face 테스트: MQTT 메시지 → 사건 → 화면 모델. 실제 방송국·화면은 쓰지 않는다."""

import json
import threading

import pytest

from demo import protocol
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
        {"state": "idle", "msg": "빛을 못 찾았어요"},  # 서 있으면 찾는 중이 아니다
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
        (protocol.cmd_topic(CAR), msg({"cmd": "approach"})),  # 명령은 듣지 않는다
        (protocol.status_topic(CAR), b"{not json"),  # 깨진 JSON
        (protocol.status_topic(CAR), b"\xff\xfe"),  # 깨진 글자
        (protocol.status_topic(CAR), msg(["moving"])),  # dict가 아님
        (protocol.status_topic(CAR), msg({"state": 3})),  # state가 글자가 아님
        (protocol.online_topic(CAR), msg({"online": "yes"})),  # online 형식이 틀림
    ],
)
def test_ignored_messages(topic, payload):
    assert parse_message(topic, payload, CAR) is None


def test_subscribes_to_status_online_and_battery_only():
    assert topics(CAR) == [
        (protocol.status_topic(CAR), 1),
        (protocol.online_topic(CAR), 1),
        (protocol.battery_topic(CAR), 0),
    ]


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
