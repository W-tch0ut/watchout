"""mqtt_listener 테스트: MQTT 메시지 → 사건 해석 → 소리. 실제 방송국은 쓰지 않는다."""

import json

import pytest

from demo import protocol
from voice.announcer import Announcer
from voice.mqtt_listener import parse_message, topics
from voice.run import dispatch

CAR = "wo-pi"


def msg(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def test_command_message():
    event = parse_message(protocol.cmd_topic(CAR), msg({"cmd": "approach", "target": "user"}), CAR)
    assert event == ("command", {"cmd": "approach", "target": "user"})


def test_status_message_uses_state_only():
    body = msg({"state": "moving", "msg": "가는 중"})
    event = parse_message(protocol.status_topic(CAR), body, CAR)
    assert event == ("state", "moving")


def test_same_format_as_car_node():
    # 차 노드가 보내는 상태 메시지(protocol.status)를 그대로 읽을 수 있어야 한다
    payload = protocol.status("checking", "낙상 확인 중").encode("utf-8")
    assert parse_message(protocol.status_topic(CAR), payload, CAR) == ("state", "checking")


@pytest.mark.parametrize(
    "topic, payload",
    [
        (protocol.cmd_topic("other-car"), msg({"cmd": "approach"})),  # 다른 차
        (protocol.fall_topic(CAR), msg({"event": "fall_suspected"})),  # 듣지 않는 토픽
        (protocol.cmd_topic(CAR), b"{not json"),  # 깨진 JSON
        (protocol.cmd_topic(CAR), b"\xff\xfe"),  # 깨진 글자
        (protocol.cmd_topic(CAR), msg(["approach"])),  # dict가 아님
        (protocol.cmd_topic(CAR), msg({"target": "user"})),  # cmd 없음
        (protocol.status_topic(CAR), msg({"state": 3})),  # state가 글자가 아님
    ],
)
def test_ignored_messages(topic, payload):
    assert parse_message(topic, payload, CAR) is None


def test_subscribes_to_cmd_status_and_speaker():
    assert topics(CAR) == [
        (protocol.cmd_topic(CAR), 1),
        (protocol.status_topic(CAR), 1),
        (protocol.speaker_topic(CAR), 1),
    ]


def test_app_speaker_button_mutes_and_unmutes():
    """앱 🔇 → 소리 없음, 🔊 → 다시 소리. Kotlin CarProtocol.speaker()와 같은 모양."""
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, lambda: 0.0)
    topic = protocol.speaker_topic(CAR)
    dispatch(announcer, parse_message(topic, b'{"on":false}', CAR))
    dispatch(announcer, parse_message(protocol.cmd_topic(CAR), b'{"cmd":"approach"}', CAR))
    assert speaker.said == []
    dispatch(announcer, parse_message(topic, protocol.speaker(True).encode(), CAR))
    dispatch(announcer, parse_message(protocol.cmd_topic(CAR), b'{"cmd":"approach"}', CAR))
    assert [i for i, _ in speaker.said] == ["cmd_approach"]
    # 깨진 값은 설정을 바꾸지 않는다
    assert parse_message(topic, b'{"on":"no"}', CAR) is None


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def music(self, on, *, ending=False):
        self.music_calls = [*getattr(self, "music_calls", []), on]

    def say(self, phrase):
        self.said.append((phrase.id, phrase.urgent))


def test_stop_from_mqtt_is_urgent():
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, lambda: 0.0)
    dispatch(announcer, parse_message(protocol.cmd_topic(CAR), msg({"cmd": "stop"}), CAR))
    assert speaker.said == [("cmd_stop", True)]


def test_real_car_sequence_announces_every_start():
    # 실제 차 순서: 명령 → moving → (도착) idle → 다시 명령 → moving
    speaker = FakeSpeaker()
    now = [0.0]
    announcer = Announcer(speaker, lambda: now[0])
    for topic, body in [
        (protocol.cmd_topic(CAR), {"cmd": "approach"}),
        (protocol.status_topic(CAR), {"state": "moving"}),
        (protocol.status_topic(CAR), {"state": "idle"}),
        (protocol.cmd_topic(CAR), {"cmd": "approach"}),
        (protocol.status_topic(CAR), {"state": "moving"}),
    ]:
        now[0] += 5.0
        dispatch(announcer, parse_message(topic, msg(body), CAR))
    assert [pid for pid, _ in speaker.said] == [
        "cmd_approach",
        "state_moving",
        "cmd_approach",
        "state_moving",
    ]


def test_car_node_arrival_and_block_make_sounds():
    # 차 노드(car/watchout_car_node.py)가 보내는 그대로: 도착은 arrived, 장애물에 막힘은 stopped
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, lambda: 0.0)
    for state, text in [("moving", "가는 중"), ("arrived", "사용자 앞에 왔어요")]:
        payload = protocol.status(state, text).encode("utf-8")
        dispatch(announcer, parse_message(protocol.status_topic(CAR), payload, CAR))
    payload = protocol.status("stopped", "앞에 장애물이 있어 멈췄어요").encode("utf-8")
    dispatch(announcer, parse_message(protocol.status_topic(CAR), payload, CAR))
    assert [pid for pid, _ in speaker.said] == ["state_moving", "state_arrived", "state_stopped"]


def test_guardian_joystick_status_is_silent():
    # 보호자 조이스틱: cmd 토픽 없이 차 상태만 온다 → "조종 중"·막힘·멈춤 모두 소리 없음
    from car.motion import DRIVE_LABEL
    from voice.mqtt_listener import JOYSTICK_STATUS_MSG

    assert JOYSTICK_STATUS_MSG == DRIVE_LABEL
    speaker = FakeSpeaker()
    now = [0.0]
    announcer = Announcer(speaker, lambda: now[0])
    for state, text in [
        ("moving", DRIVE_LABEL),
        ("stopped", "🚧 앞에 장애물이 있어 앞으로 못 가요"),
        ("idle", "대기 중"),
    ]:
        now[0] += 0.5
        body = msg({"state": state, "msg": text})
        dispatch(announcer, parse_message(protocol.status_topic(CAR), body, CAR))
    assert speaker.said == []


class BrokenSpeaker(FakeSpeaker):
    """처음 한 번은 스피커 오류를 낸다 (장치 빠짐 등)."""

    def __init__(self):
        super().__init__()
        self.fail_next = True

    def say(self, phrase):
        if self.fail_next:
            self.fail_next = False
            raise OSError("speaker gone")
        super().say(phrase)


class FakeMessage:
    def __init__(self, topic, payload):
        self.topic = topic
        self.payload = payload


def test_callback_error_does_not_end_the_listener():
    # 콜백에서 예외가 나가면 paho가 loop_forever를 끝내 그 뒤 안내가 모두 끊긴다 (#214)
    from voice.mqtt_listener import message_handler

    speaker = BrokenSpeaker()
    now = [0.0]
    announcer = Announcer(speaker, lambda: now[0])
    errors = []
    handler = message_handler(announcer, CAR, on_error=errors.append)

    handler(None, None, FakeMessage(protocol.cmd_topic(CAR), msg({"cmd": "approach"})))
    now[0] += 5.0
    handler(None, None, FakeMessage(protocol.cmd_topic(CAR), msg({"cmd": "stop"})))

    assert [type(e) for e in errors] == [OSError]
    assert speaker.said == [("cmd_stop", True)]


class VolumeSpeaker(FakeSpeaker):
    def __init__(self):
        super().__init__()
        self.percents = []

    def set_volume_percent(self, percent):
        self.percents.append(percent)


def test_app_speaker_volume_is_applied():
    """앱 소리 크기 (#254): {"on":true,"volume":50} → 스피커 크기 50%. 크기가 없으면 그대로 둔다."""
    speaker = VolumeSpeaker()
    announcer = Announcer(speaker, lambda: 0.0)
    topic = protocol.speaker_topic(CAR)
    dispatch(announcer, parse_message(topic, protocol.speaker(True, 50).encode(), CAR))
    assert speaker.percents == [50]
    assert announcer.muted is False
    # 옛 폰 앱(크기 없음)은 크기를 바꾸지 않는다
    dispatch(announcer, parse_message(topic, b'{"on":false}', CAR))
    assert speaker.percents == [50]
    assert announcer.muted is True
    # 꺼 둔 채로 크기만 바꿔도 꺼진 채로 크기를 기억한다
    dispatch(announcer, parse_message(topic, b'{"on":false,"volume":100}', CAR))
    assert speaker.percents == [50, 100]
    assert announcer.muted is True


def test_volume_on_speaker_without_volume_control_is_ignored():
    # 크기를 못 바꾸는 스피커(옛 가짜)에도 예외가 나지 않는다
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, lambda: 0.0)
    dispatch(announcer, parse_message(protocol.speaker_topic(CAR), b'{"on":true,"volume":30}', CAR))
    assert announcer.muted is False


def test_show_busy_reply_is_silent_but_show_cues_beep():
    # 재롱잔치 (#252): 신호는 소리, 재롱 중 다른 명령을 거절한 답은 소리 없음
    from voice.mqtt_listener import SHOW_BUSY_STATUS_MSG

    assert SHOW_BUSY_STATUS_MSG == protocol.SHOW_BUSY_MSG
    busy = protocol.status(protocol.SHOW_STATE, protocol.SHOW_BUSY_MSG).encode("utf-8")
    assert parse_message(protocol.status_topic(CAR), busy, CAR) is None
    cue = protocol.status(protocol.SHOW_STATE, "🎉 빙글빙글 한 바퀴").encode("utf-8")
    assert parse_message(protocol.status_topic(CAR), cue, CAR) == ("state", "show")
