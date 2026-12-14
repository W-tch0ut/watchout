"""데모 차 낙상 확인 (#257): 판단 못 함·오류에도 결과를 꼭 보낸다."""

from __future__ import annotations

import argparse
import json
import sys
import types

import pytest

from demo import protocol

pytest.importorskip("paho.mqtt.client")  # CI는 requirements.txt로 깔림

# 데모 차는 내장 브로커(amqtt)를 불러온다. 시험에는 필요 없어서
# 없으면 불러오는 동안만 가짜로 채운다.
# 가짜를 남겨 두면 다른 테스트(car/tests/test_mqtt_flow_check.py)가 amqtt 가 깔린 줄 알고 돈다.
_planted: list[str] = []
if "amqtt.broker" not in sys.modules:
    try:
        import amqtt.broker  # noqa: F401
    except ImportError:
        fake = types.ModuleType("amqtt")
        fake_broker = types.ModuleType("amqtt.broker")
        fake_broker.Broker = object
        sys.modules["amqtt"] = fake
        sys.modules["amqtt.broker"] = fake_broker
        _planted = ["amqtt", "amqtt.broker"]
try:
    from demo import car as democar  # noqa: E402
finally:
    for _name in _planted:
        sys.modules.pop(_name, None)


class FakeClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    def publish(self, topic: str, payload: str, qos: int = 0) -> None:
        self.published.append((topic, payload))


def make_car(vision: str, monkeypatch: pytest.MonkeyPatch) -> democar.DemoCar:
    monkeypatch.setattr(democar.time, "sleep", lambda _s: None)
    monkeypatch.setattr(democar, "capture_photo", lambda _p: None)
    args = argparse.Namespace(id="demo-car", vision=vision, port=1883, video=False)
    car = democar.DemoCar(args, {"user": {}, "emergency_number": "119"})
    car.client = FakeClient()
    return car


def results(car: democar.DemoCar) -> list[dict]:
    topic = protocol.fall_result_topic("demo-car")
    return [json.loads(p) for t, p in car.client.published if t == topic]


EVENT = protocol.FallEvent(ts=1796000000000, impact_g=3.1, source="sensor")


def test_vision_none_sends_checked_false(monkeypatch):
    car = make_car("none", monkeypatch)
    car._check_fall(EVENT)
    (r,) = results(car)
    assert r["checked"] is False and r["confirmed"] is False
    assert r["ts"] == EVENT.ts


def test_ask_without_input_window_does_not_hang_and_sends_checked_false(monkeypatch):
    car = make_car("ask", monkeypatch)

    def no_input(_prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", no_input)
    car._check_fall(EVENT)
    (r,) = results(car)
    assert r["checked"] is False


def test_error_while_checking_still_sends_a_result(monkeypatch):
    car = make_car("auto", monkeypatch)

    def broken(_p):
        raise OSError("camera")

    monkeypatch.setattr(democar, "capture_photo", broken)
    car._check_fall(EVENT)
    (r,) = results(car)
    assert r["checked"] is False and r["confirmed"] is False


def test_deny_is_a_real_judgement(monkeypatch):
    car = make_car("deny", monkeypatch)
    car._check_fall(EVENT)
    (r,) = results(car)
    assert r["confirmed"] is False and "checked" not in r
