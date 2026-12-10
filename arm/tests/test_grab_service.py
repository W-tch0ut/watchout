"""옛 grab 경로가 진짜 팔 토픽을 쓰지 않는지 시험 (#219). 진짜 MQTT 에는 붙지 않는다."""

import json
import sys
import types
from pathlib import Path

ARM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ARM))
sys.path.insert(0, str(ARM / "legacy"))  # 옛 grab 경로는 arm/legacy/ 로 옮김 (#219)
import config  # noqa: E402
import grab_service  # noqa: E402
import mqtt_login  # noqa: E402


class FakeClient:
    """paho Client 흉내: 무엇을 듣고 어디로 보냈는지만 적어 둔다"""

    def __init__(self, *_a, **_kw):
        self.subscribed = []
        self.published = []
        self.on_message = None

    def connect(self, *_a, **_kw):
        pass

    def subscribe(self, topic, qos=0):
        self.subscribed.append(topic)

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, retain))

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        pass


def fake_paho(monkeypatch):
    """paho.mqtt.client 자리에 FakeClient 를 끼운다 (네트워크 안 씀)"""
    client_mod = types.ModuleType("paho.mqtt.client")
    client_mod.Client = FakeClient
    client_mod.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
    mqtt_pkg = types.ModuleType("paho.mqtt")
    mqtt_pkg.client = client_mod
    paho_pkg = types.ModuleType("paho")
    paho_pkg.mqtt = mqtt_pkg
    monkeypatch.setitem(sys.modules, "paho", paho_pkg)
    monkeypatch.setitem(sys.modules, "paho.mqtt", mqtt_pkg)
    monkeypatch.setitem(sys.modules, "paho.mqtt.client", client_mod)
    monkeypatch.setattr(mqtt_login, "use_mqtt_login", lambda _client: None)  # 비밀번호 읽기 건너뜀


def test_sim_topics_are_not_the_real_arm_topics():
    # 차 노드는 진짜 arm/status 를 정확히 듣는다 → 가상 토픽은 달라야 한다
    assert config.ARM_SIM_CMD_TOPIC != config.ARM_CMD_TOPIC
    assert config.ARM_SIM_STATUS_TOPIC != config.ARM_STATUS_TOPIC
    assert "/arm/" not in config.ARM_SIM_CMD_TOPIC
    assert "/arm/" not in config.ARM_SIM_STATUS_TOPIC


def test_old_grab_link_listens_and_answers_only_on_sim_topics(monkeypatch):
    fake_paho(monkeypatch)
    link = grab_service.MqttGrabLink(log=lambda *_a: None)

    assert link.client.subscribed == [config.ARM_SIM_CMD_TOPIC]  # 진짜 arm/cmd 는 듣지 않음
    link.publish({"id": "a1", "state": "done", "result": "handed"})
    topic, payload, retain = link.client.published[0]
    assert topic == config.ARM_SIM_STATUS_TOPIC  # 진짜 arm/status 로 가짜 결과를 보내지 않음
    assert retain is False  # 남겨 두는 메시지 아님 (다시 붙을 때 옛 결과가 안 옴)
    assert json.loads(payload)["result"] == "handed"


def test_camera_names_live_in_config_and_old_name_still_works():
    # 팔 서비스(30)는 config 에서 가져가고, 옛 import 도 같은 함수를 받는다
    assert grab_service.camera_names is config.camera_names
    # 내 모델(my_best)이 있는 PC 는 같은 이름이 더 붙으므로 "들어 있나"만 본다
    assert "cell phone" in config.camera_names("phone")
    assert config.camera_names("unknown-thing") == []
