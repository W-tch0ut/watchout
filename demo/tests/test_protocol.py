"""demo.protocol 테스트: 폰·워치(CarProtocol.kt)와 같은 토픽·형식을 만들고 읽는지 본다."""

import json

import pytest

from demo import protocol

# ── 토픽 ────────────────────────────────────────────


def test_topics_match_watch_side():
    assert protocol.cmd_topic("demo-car") == "watchout/cars/demo-car/cmd"
    assert protocol.status_topic("demo-car") == "watchout/cars/demo-car/status"
    assert protocol.fall_topic("demo-car") == "watchout/cars/demo-car/fall"
    assert protocol.fall_result_topic("demo-car") == "watchout/cars/demo-car/fall/result"


def test_arm_topics_and_stop():
    assert protocol.arm_cmd_topic("wo-pi") == "watchout/cars/wo-pi/arm/cmd"
    assert protocol.arm_status_topic("wo-pi") == "watchout/cars/wo-pi/arm/status"
    assert json.loads(protocol.arm_stop()) == {"cmd": "stop", "source": "car"}


def test_arm_camera_turns_the_wrist_camera_on_and_off():
    assert json.loads(protocol.arm_camera(True)) == {
        "cmd": "camera",
        "on": True,
        "source": "car",
        "exposure": "auto",
    }
    assert json.loads(protocol.arm_camera(False)) == {"cmd": "camera", "on": False, "source": "car"}


def test_arm_camera_can_fix_exposure_for_beacon_search():
    msg = json.loads(protocol.arm_camera(True, protocol.ARM_BEACON_EXPOSURE))
    assert msg == {"cmd": "camera", "on": True, "source": "car", "exposure": 50}
    # 없으면 자동 밝기를 적어 보낸다 (팔 서비스는 노출 없는 켜기에 지금 노출을 유지하므로)
    assert json.loads(protocol.arm_camera(True))["exposure"] == "auto"


# ── 명령 읽기·설명 ──────────────────────────────────────


def test_parse_command_sent_by_watch():
    # CarProtocolTest.kt 의 기대값과 같은 문자열
    payload = (
        '{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":1795000000000}'
    ).encode()

    cmd = protocol.parse_command(payload)

    assert cmd == protocol.Command(
        "approach", "gesture", "부르기", 1_795_000_000_000, {"target": "user"}
    )
    assert cmd.description == "사용자 쪽으로 다가갑니다"


def test_voice_command_format_from_issue_71():
    # 워치 음성 명령(#71 RobotCommand.toJson)은 source·ts 없이 온다
    cases = {
        '{"cmd":"stop"}': "멈춥니다",
        '{"cmd":"grab","target":"phone"}': "로봇팔로 휴대폰을 집어 옵니다",
        '{"cmd":"turn","angle_deg":90}': "왼쪽으로 90° 돕니다",
        '{"cmd":"turn","angle_deg":-90}': "오른쪽으로 90° 돕니다",
        '{"cmd":"move","dist_cm":-30}': "뒤로 30cm 갑니다",
        '{"cmd":"follow","target":"user"}': "사용자를 따라갑니다",
    }
    for payload, text in cases.items():
        cmd = protocol.parse_command(payload)
        assert cmd.source == ""
        assert cmd.description == text, payload


def test_object_particle():
    assert protocol.describe("grab", {"target": "cup"}) == "로봇팔로 컵을 집어 옵니다"
    assert protocol.describe("grab", {"target": "box"}) == "로봇팔로 box을(를) 집어 옵니다"
    assert protocol.describe("grab", {"target": "x리모"}) == "로봇팔로 x리모를 집어 옵니다"


def test_parse_command_from_button_and_unknown_command():
    cmd = protocol.parse_command('{"cmd":"fly","source":"button","gesture":null,"ts":1}')

    assert cmd.gesture is None
    assert cmd.description == "모르는 명령(fly)"


def test_strafe_command_keeps_id_in_args_and_describes_side():
    cmd = protocol.parse_command('{"cmd":"strafe","dist_cm":3,"source":"arm","id":"a1"}')
    assert cmd.source == "arm"
    assert cmd.args == {"dist_cm": 3, "id": "a1"}
    assert cmd.description == "왼쪽으로 3cm 옆걸음합니다"
    assert protocol.describe("strafe", {"dist_cm": -5}) == "오른쪽으로 5cm 옆걸음합니다"


def test_object_approach_is_described_as_going_to_the_object():
    args = {"target": "object", "x_cm": 100, "y_cm": -11}
    assert protocol.describe("approach", args) == "물건 앞으로 갑니다"
    assert protocol.describe("approach", {"target": "user"}) == "사용자 쪽으로 다가갑니다"


def test_null_or_non_text_tags_are_read_as_empty_not_none_text():
    # str(None)이면 "None"이 되어 진짜 출처처럼 보인다 → 글자가 아니면 기본값 ""
    cmd = protocol.parse_command('{"cmd":"stop","source":null,"ts":null}')
    assert cmd.cmd == "stop"
    assert cmd.source == ""
    assert protocol.parse_command('{"cmd":"stop","source":5}').source == ""
    fall = protocol.parse_fall('{"event":"fall_suspected","source":null}')
    assert fall.source == ""
    status = protocol.parse_arm_status('{"state":"done","result":null}')
    assert status.result == ""


def test_bad_messages_are_ignored():
    assert protocol.parse_command(b"\xff\xfe") is None
    assert protocol.parse_command("not json") is None
    assert protocol.parse_command("[1,2]") is None
    assert protocol.parse_command('{"source":"button"}') is None
    assert protocol.parse_fall('{"event":"other"}') is None


# ── 상태·팔 ──────────────────────────────────────────


def test_messages_to_watch_keep_korean():
    assert json.loads(protocol.status("moving", "가는 중")) == {"state": "moving", "msg": "가는 중"}
    assert '"msg": "알림 보냄"' in protocol.fall_result(True, "알림 보냄")
    assert json.loads(protocol.fall_result(False, "아님"))["confirmed"] is False


def test_status_carries_command_id_only_when_given():
    assert "id" not in json.loads(protocol.status("idle", "대기 중"))
    assert json.loads(protocol.status("idle", "다 움직였어요", "a1"))["id"] == "a1"


def test_parse_arm_status_from_arm_program():
    working = protocol.parse_arm_status('{"id":"g1","state":"working","step":"집기","ts":1}')
    done = protocol.parse_arm_status(
        '{"id":"g1","state":"done","result":"picked","msg":"집었어요"}'
    )
    assert working == protocol.ArmStatus(state="working", result="", cmd_id="g1")
    assert done.result == "picked"
    assert protocol.parse_arm_status('{"id":"g1"}') is None
    assert protocol.parse_arm_status(b"not json") is None
    assert working.angle_deg is None and working.offset_cm is None


def test_parse_arm_status_reads_wrist_measure():
    measured = protocol.parse_arm_status(
        '{"id":"m1","state":"done","result":"measured","angle":-25.0,"offset_cm":[8.5,6.4]}'
    )
    assert measured.angle_deg == -25.0
    assert measured.offset_cm == (8.5, 6.4)
    zero = protocol.parse_arm_status(
        '{"state":"done","result":"measured","angle":0,"offset_cm":[0,0]}'
    )
    assert zero.angle_deg == 0.0  # 0은 잰 값
    assert zero.offset_cm == (0.0, 0.0)
    angle_only = protocol.parse_arm_status(
        '{"state":"done","result":"failed","reason":"turned","angle":40}'
    )
    assert angle_only.angle_deg == 40.0
    assert angle_only.offset_cm is None


@pytest.mark.parametrize(
    "extra",
    [
        '"angle":null,"offset_cm":null',
        '"angle":true,"offset_cm":[1]',
        '"angle":"x","offset_cm":[1,"y"]',
        '"angle":1e999,"offset_cm":{"a":1}',
    ],
)
def test_parse_arm_status_ignores_odd_measure(extra):
    status = protocol.parse_arm_status('{"state":"done","result":"failed",' + extra + "}")

    assert status is not None  # 예외 없이 읽는다
    assert status.angle_deg is None
    assert status.offset_cm is None


# ── 낙상 ────────────────────────────────────────────


def test_parse_fall():
    event = protocol.parse_fall(
        '{"event":"fall_suspected","ts":5,"impact_g":3.25,"source":"test_button"}'
    )

    assert event == protocol.FallEvent(5, 3.25, "test_button")


def test_confirmed_fall_result_carries_fall_time_moving_and_photo():
    """#78: 쓰러짐 확정이면 폰이 알림·문자에 쓸 값을 돌려준다.
    필드 이름은 폰 CarProtocol.parseFallResult와 같다."""
    event = protocol.FallEvent(1795000000000, 3.2, "sensor")

    data = json.loads(
        protocol.fall_result(True, "확인", event=event, moving=False, photo_jpeg=b"\x01\x02\x03")
    )

    assert data == {
        "confirmed": True,
        "msg": "확인",
        "ts": 1795000000000,
        "impact_g": 3.2,
        "moving": False,
        "photo_b64": "AQID",
    }


def test_unconfirmed_fall_result_never_carries_photo():
    event = protocol.FallEvent(5, 3.0, "sensor")

    data = json.loads(
        protocol.fall_result(False, "아님", event=event, moving=True, photo_jpeg=b"jpg")
    )

    assert data == {"confirmed": False, "msg": "아님", "ts": 5, "impact_g": 3.0}


def test_too_big_or_missing_photo_is_left_out():
    assert protocol.encode_photo(None) is None
    assert protocol.encode_photo(b"") is None
    assert protocol.encode_photo(b"x" * (protocol.MAX_PHOTO_BYTES + 1)) is None
    assert protocol.encode_photo(b"x" * protocol.MAX_PHOTO_BYTES) is not None


# ── 살아 있음 (online, #126) ──────────────────────────


class _FakeMqtt:
    """paho Client 대신: will_set·publish 부른 내용을 기록한다."""

    def __init__(self):
        self.will = None
        self.published = []
        self.info = "info"

    def will_set(self, topic, payload, qos, retain):
        self.will = (topic, payload, qos, retain)

    def publish(self, topic, payload, qos, retain):
        self.published.append((topic, payload, qos, retain))
        return self.info


class _Info:
    """paho MessageInfo 대신. error가 있으면 wait_for_publish에서 그 오류를 낸다."""

    def __init__(self, error=None):
        self.error = error
        self.waited = None

    def wait_for_publish(self, timeout):
        self.waited = timeout
        if self.error is not None:
            raise self.error


def test_online_message_round_trip():
    assert protocol.online_topic("wo-pi") == "watchout/cars/wo-pi/online"
    assert protocol.parse_online(protocol.online(True)) is True
    assert protocol.parse_online(protocol.online(False).encode("utf-8")) is False


def test_at_owner_message_round_trip():
    # 차가 주인 앞인지 (#297): 폰은 true면 가져와·물어와 빛을 켜지 않는다
    assert protocol.at_owner_topic("wo-pi") == "watchout/cars/wo-pi/at_owner"
    assert protocol.parse_at_owner(protocol.at_owner(True)) is True
    assert protocol.parse_at_owner(protocol.at_owner(False).encode("utf-8")) is False


def test_bad_at_owner_messages_are_ignored():
    for bad in ["", "not json", "[]", '{"at_owner": 1}', '{"at_owner": "yes"}', '{"online": true}']:
        assert protocol.parse_at_owner(bad) is None


def test_publish_at_owner_is_retained():
    # 늦게 붙은 폰도 바로 알게 붙여 둔다 (QoS 1, retained)
    client = _FakeMqtt()
    protocol.publish_at_owner(client, "wo-pi", True)
    protocol.publish_at_owner(client, "wo-pi", False)
    assert [protocol.parse_at_owner(p[1]) for p in client.published] == [True, False]
    assert all(
        p[0] == "watchout/cars/wo-pi/at_owner" and p[2] == 1 and p[3] is True
        for p in client.published
    )


def test_video_auth_topic():
    assert protocol.video_auth_topic("wo-pi") == "watchout/cars/wo-pi/video/auth"


def test_bad_online_messages_are_ignored():
    for bad in ["", "not json", "[]", '{"online": "yes"}', '{"state": "idle"}']:
        assert protocol.parse_online(bad) is None


def test_will_says_offline_and_is_retained():
    # 차가 갑자기 죽어도 브로커가 대신 "꺼졌어요"를 붙여 두게 한다 (#126)
    client = _FakeMqtt()
    protocol.set_online_will(client, "wo-pi")
    topic, payload, qos, retain = client.will
    assert topic == "watchout/cars/wo-pi/online"
    assert protocol.parse_online(payload) is False
    assert qos == 1 and retain is True


def test_publish_online_is_retained_birth_and_death():
    client = _FakeMqtt()
    assert protocol.publish_online(client, "wo-pi", True) == "info"
    protocol.publish_online(client, "wo-pi", False)
    assert [protocol.parse_online(p[1]) for p in client.published] == [True, False]
    assert all(p[0] == "watchout/cars/wo-pi/online" and p[3] is True for p in client.published)


def test_announce_offline_waits_briefly_for_the_message():
    client = _FakeMqtt()
    client.info = _Info()
    assert protocol.announce_offline(client, "wo-pi", timeout_s=0.5) is True
    assert client.info.waited == 0.5
    assert protocol.parse_online(client.published[0][1]) is False
    assert client.published[0][3] is True  # retained


def test_announce_offline_does_not_block_shutdown_when_already_disconnected():
    # 이미 끊겨 있으면 paho가 RuntimeError를 낸다 → 끝내기는 계속돼야 한다 (그때는 유언이 대신 간다)
    for error in [RuntimeError("no conn"), ValueError("queue full")]:
        client = _FakeMqtt()
        client.info = _Info(error)
        assert protocol.announce_offline(client, "wo-pi") is False


# ── 로봇카 찾기 ────────────────────────────────────────


def test_discovery_packet_matches_watch_parser():
    data = json.loads(protocol.discovery("demo-car", "데모", "192.168.0.34", 1883))

    assert data == {
        "type": "watchout_car",
        "id": "demo-car",
        "name": "데모",
        "host": "192.168.0.34",
        "port": 1883,
    }


def test_default_car_name_tells_two_demo_pcs_apart():
    # 2026-12-02: 두 PC가 똑같이 "데모 로봇카(PC)"로 방송해서 폰이 엉뚱한 PC에 붙었다 (#126)
    assert protocol.default_car_name("192.168.0.68") == "데모 로봇카(PC .68)"
    assert protocol.default_car_name("192.168.0.68") != protocol.default_car_name("192.168.0.34")
    assert protocol.default_car_name("my-pc.local") == "데모 로봇카(PC my-pc.local)"


def test_drive_command_round_trip():
    """조이스틱 조종 (#205): 폰 CarProtocol.drive와 같은 모양. 값은 args로 간다."""
    cmd = protocol.parse_command(protocol.drive(0.2, -0.1, 0.5, ts=123))
    assert cmd.cmd == protocol.DRIVE_CMD == "drive"
    assert cmd.source == "button"
    assert cmd.ts == 123
    assert cmd.args == {"vx": 0.2, "vy": -0.1, "wz": 0.5}
    assert cmd.description == "🎮 조종 중"


# ── 브로커 아이디·비밀번호 (#135) ──


class _FakeClient:
    """username_pw_set 만 기록하는 가짜 MQTT client"""

    def __init__(self):
        self.login = None

    def username_pw_set(self, user, password):
        self.login = (user, password)


def test_no_login_env_means_no_password():
    assert protocol.mqtt_login({}) is None
    client = _FakeClient()
    assert protocol.use_mqtt_login(client, {}) is False
    assert client.login is None  # 지금처럼 비밀번호 없이 접속


def test_login_env_is_used():
    env = {"WATCHOUT_MQTT_USER": "car", "WATCHOUT_MQTT_PASS": "p a$$ 1"}
    client = _FakeClient()
    assert protocol.use_mqtt_login(client, env) is True
    assert client.login == ("car", "p a$$ 1")  # 비밀번호는 빈칸·기호도 그대로


def test_half_login_env_fails_without_showing_password():
    with pytest.raises(ValueError, match="WATCHOUT_MQTT_PASS"):
        protocol.mqtt_login({"WATCHOUT_MQTT_USER": "car"})
    with pytest.raises(ValueError) as err:
        protocol.mqtt_login({"WATCHOUT_MQTT_PASS": "secret123"})
    assert "secret123" not in str(err.value)


def test_user_with_space_fails():
    with pytest.raises(ValueError, match="빈칸"):
        protocol.mqtt_login({"WATCHOUT_MQTT_USER": "car ", "WATCHOUT_MQTT_PASS": "x"})


def test_login_refused_codes():
    assert protocol.login_refused(5) and protocol.login_refused(134)
    assert not protocol.login_refused(0) and not protocol.login_refused(3)
    assert protocol.connect_failed(5) and not protocol.connect_failed(0)


# ── 이상한 값에도 예외를 내지 않기 (#214) ──────────────────
# 해석에서 예외가 나면 paho의 받는 스레드가 죽어 그 뒤 '멈춰'를 못 받는다.


@pytest.mark.parametrize("ts", [None, "abc", [], {}, True, float("inf"), "nan", 1e400])
def test_stop_with_a_broken_ts_is_still_a_stop(ts):
    payload = json.dumps({"cmd": "stop", "ts": ts}, allow_nan=True)
    cmd = protocol.parse_command(payload)
    assert cmd is not None
    assert cmd.cmd == "stop"
    assert cmd.ts == 0


def test_numeric_text_ts_is_read_as_a_number():
    assert protocol.parse_command('{"cmd":"move","dist_cm":10,"ts":"1795000000000"}').ts == (
        1795000000000
    )
    assert protocol.parse_command('{"cmd":"move","ts":1795000000000.7}').ts == 1795000000000


def test_non_text_gesture_is_dropped():
    assert protocol.parse_command('{"cmd":"approach","gesture":42}').gesture is None


@pytest.mark.parametrize(
    "fields",
    [
        {"ts": None, "impact_g": None},
        {"ts": "abc", "impact_g": "x"},
        {"ts": [], "impact_g": {}},
    ],
)
def test_fall_with_broken_numbers_is_still_checked(fields):
    payload = json.dumps({"event": "fall_suspected", "source": "sensor", **fields})
    event = protocol.parse_fall(payload)
    assert event == protocol.FallEvent(ts=0, impact_g=0.0, source="sensor")


def test_deeply_nested_json_is_ignored_not_crashing():
    assert protocol.parse_command("[" * 100_000 + "]" * 100_000) is None


def test_command_id_is_kept_in_args_and_readable():
    cmd = protocol.parse_command('{"cmd":"move","dist_cm":10,"id":"abc"}')
    assert cmd.cmd_id == "abc"
    assert cmd.args["id"] == "abc"  # 차 노드가 args에서 읽는다
    assert protocol.parse_command('{"cmd":"move","id":7}').cmd_id is None


def test_guard_callback_keeps_the_thread_alive_and_reports():
    errors = []
    calls = []

    def handler(client, userdata, message):
        calls.append(message)
        if message == "bad":
            raise ValueError("boom")

    guarded = protocol.guard_callback(handler, errors.append)
    guarded(None, None, "bad")  # 예외가 밖으로 나오지 않는다
    guarded(None, None, "stop")
    assert calls == ["bad", "stop"]
    assert [type(e) for e in errors] == [ValueError]


def test_emergency_stop_is_still_a_stop():
    """🛑 강제 정지는 stop + emergency. 모르는 차도 그냥 stop으로 멈춘다."""
    cmd = protocol.parse_command(protocol.emergency_stop("button", 5))
    assert cmd.cmd == "stop" and cmd.source == "button" and cmd.ts == 5
    assert protocol.is_emergency_stop(cmd)
    assert not protocol.is_emergency_stop(protocol.parse_command('{"cmd":"stop"}'))
    assert not protocol.is_emergency_stop(
        protocol.parse_command('{"cmd":"stop","emergency":"yes"}')
    )
    # 폰 CarProtocol.emergencyStop()이 만드는 모양 그대로
    phone = '{"cmd":"stop","emergency":true,"source":"button","gesture":null,"ts":1}'
    assert protocol.is_emergency_stop(protocol.parse_command(phone))


def test_ping_topic_and_prefix():
    assert protocol.ping_topic("wo-pi", "+") == "watchout/cars/wo-pi/ping/+"
    assert protocol.ping_topic("wo-pi", "p1").startswith(protocol.ping_prefix("wo-pi"))


def test_ping_interval():
    # 폰 CarLink가 보내는 모양 그대로
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":1000}') == 1.0
    for old in ('{"ts":1}', '{"every_ms":0}', '{"every_ms":"x"}', '{"every_ms":true}', "nope"):
        assert protocol.parse_ping_every_s(old) is None


def test_unjudged_fall_result_says_checked_false_and_is_never_confirmed():
    """카메라로 판단하지 못함(#257): checked:false, 확정일 수 없고 사진·움직임도 넣지 않는다"""
    event = protocol.FallEvent(ts=1796000000000, impact_g=3.1, source="sensor")
    data = json.loads(
        protocol.fall_result(
            True, "모름", event=event, moving=False, photo_jpeg=b"\x01", checked=False
        )
    )
    assert data["checked"] is False
    assert data["confirmed"] is False
    assert "moving" not in data and "photo_b64" not in data
    assert data["ts"] == 1796000000000
    # 판단했으면 checked를 넣지 않는다 (옛 폰과 같은 모양)
    assert "checked" not in json.loads(protocol.fall_result(False, "아님", event=event))


def test_status_with_stop_reason_and_retry():
    """#269: 멈춘 까닭·다시 할 수 있나. 넣지 않으면 옛 모양 그대로."""
    assert json.loads(protocol.status("idle", "대기 중")) == {"state": "idle", "msg": "대기 중"}
    data = json.loads(protocol.status("stopped", "막힘", reason="obstacle", retry=True))
    assert data == {"state": "stopped", "msg": "막힘", "reason": "obstacle", "retry": True}
    assert "obstacle" in protocol.STOP_REASONS
    # 팔 답 reason과 같은 이름, 팔이 못 잡음 (팔 담당 의견)
    assert {"stop_unconfirmed", "grab_failed"} <= set(protocol.STOP_REASONS)
    assert "arm_unconfirmed" not in protocol.STOP_REASONS
    assert protocol.NO_RETRY_REASONS <= set(protocol.STOP_REASONS)


def test_retry_command_round_trip():
    cmd = protocol.parse_command(protocol.retry(source="button", ts=5))
    assert cmd is not None and cmd.cmd == protocol.RETRY_CMD and cmd.ts == 5
    assert cmd.description == "멈춘 일을 다시 합니다"


def test_finite_float_rejects_huge_and_non_numbers():
    """JSON 정수는 자릿수 제한이 없다: float()·isfinite()가 OverflowError를 냈다 (#262)"""
    huge = 10**400
    assert protocol.finite_float(huge) is None
    assert protocol.finite_float(-huge) is None
    assert protocol.finite_float(float("nan")) is None
    assert protocol.finite_float(True) is None
    assert protocol.finite_float("1") is None
    assert protocol.finite_float(3) == 3.0
    assert protocol.finite_float(-0.5) == -0.5


def test_huge_numbers_in_messages_do_not_raise():
    big = "1" + "0" * 400
    event = protocol.parse_fall('{"event":"fall_suspected","ts":1,"impact_g":' + big + "}")
    assert event is not None and event.impact_g == 0.0
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":' + big + "}") is None


def test_too_long_ping_interval_is_treated_like_an_old_phone():
    """간격을 아주 길게 믿으면 차의 연결 끊김 멈춤이 사실상 꺼진다 (#262)"""
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":5000}') == 5.0
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":10000}') == 10.0
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":10001}') is None
    assert protocol.parse_ping_every_s('{"ts":1,"every_ms":3600000}') is None


def test_speaker_message_with_volume():
    """앱 🔊 소리 크기 (#254). Kotlin CarProtocol.speaker(on, volume)와 같은 모양"""
    assert json.loads(protocol.speaker(True)) == {"on": True}
    assert json.loads(protocol.speaker(False, 50)) == {"on": False, "volume": 50}
    assert protocol.parse_speaker(protocol.speaker(True, 50)) is True
    assert protocol.parse_speaker_volume(protocol.speaker(True, 50)) == 50


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ('{"on":true}', None),  # 옛 폰 앱: 크기를 바꾸지 않음
        ('{"on":true,"volume":"50"}', None),
        ('{"on":true,"volume":true}', None),
        ('{"on":true,"volume":null}', None),
        ('{"on":true,"volume":NaN}', None),
        ('{"on":true,"volume":62.6}', 63),
        ('{"on":true,"volume":250}', 100),
        ('{"on":true,"volume":-5}', 0),
        ("깨짐", None),
    ],
)
def test_parse_speaker_volume_odd_values(payload, expected):
    # 이상한 값에도 예외를 내지 않는다 (#214)
    assert protocol.parse_speaker_volume(payload) == expected


def test_show_command_round_trip_and_description():
    # 재롱잔치 (#252): name 없으면 dance, 모르는 이름은 None
    cmd = protocol.parse_command(protocol.show("dance2", source="chat", ts=5))
    assert (cmd.cmd, cmd.source, cmd.ts) == ("show", "chat", 5)
    assert protocol.show_name(cmd.args) == "dance2"
    assert protocol.show_name({"name": "trick"}) == "dance2"  # 예전 묘기 → 재롱 2 (옛 앱)
    assert protocol.show_name({}) == "dance"
    assert protocol.show_name({"name": "moonwalk"}) is None
    assert protocol.show_name({"name": 3}) is None
    assert protocol.describe("show", {"name": "dance"}) == "🎉 재롱 1 보여 줘요"
    assert protocol.describe("show", {"name": "dance2"}) == "🎉 재롱 2 보여 줘요"
    assert protocol.describe("show", {"name": "x"}) == "모르는 재롱이에요"


def test_show_names_match_car_show_runner():
    # 차가 아는 이름(car/show.py)과 규약 이름이 같아야 한다
    from car.show import SHOWS

    assert set(SHOWS) == set(protocol.SHOW_NAMES)
    assert all(SHOWS[n][0] == label for n, label in protocol.SHOW_NAMES.items())  # 화면 이름도 같다


def test_battery_round_trip():
    assert protocol.battery_topic("wo-pi") == "watchout/cars/wo-pi/battery"
    assert json.loads(protocol.battery(7820, 64)) == {"mv": 7820, "percent": 64}
    assert protocol.parse_battery(protocol.battery(7820, 64)) == 64


@pytest.mark.parametrize(
    "payload, expected",
    [
        ('{"percent": 150}', 100),
        ('{"percent": -3}', 0),
        ('{"percent": 63.6}', 64),
        ('{"percent": true}', None),
        ('{"percent": null}', None),
        ('{"mv": 7800}', None),
        ("not json", None),
        ('{"percent": 1' + "0" * 400 + "}", None),
    ],
)
def test_parse_battery_odd_values(payload, expected):
    assert protocol.parse_battery(payload) == expected


def test_fold_arm_go_home_only_when_true():
    """보호자 상황 종료(#275): go_home + fold_arm true일 때만 팔을 접고 집으로."""
    folded = protocol.parse_command('{"cmd":"go_home","fold_arm":true,"source":"guardian","ts":1}')
    assert protocol.wants_fold_arm(folded)
    assert folded.source == "guardian"
    for raw in (
        '{"cmd":"go_home"}',
        '{"cmd":"go_home","fold_arm":"yes"}',
        '{"cmd":"go_home","fold_arm":1}',
        '{"cmd":"stop","fold_arm":true}',
    ):
        assert not protocol.wants_fold_arm(protocol.parse_command(raw))
