"""시험 도구에서 차 스피커로 펫 소리 내기 (sound_bridge.py가 켜져 있어야 함). 부저 대신."""

import json

import mqtt_tool
import paho.mqtt.client as mqtt

TOPIC = "watchout/test/sound"
START, TICK, FOUND, DONE, FAIL = (
    "state_searching",
    "cmd_move",
    "cmd_approach",
    "state_arrived",
    "state_not_found",
)
_client = None


def sound(clip):
    global _client
    if _client is None:
        _client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="test-sound")
        mqtt_tool.connect(_client)
        _client.loop_start()
    _client.publish(TOPIC, json.dumps({"clip": clip}), qos=1)
