"""demo.discovery 테스트: 방송 주소·브로커 설정 (#214)."""

import json
import socket
import threading

from demo import discovery, protocol


def test_subnet_broadcast_replaces_the_last_number():
    assert discovery.subnet_broadcast("192.168.0.68") == "192.168.0.255"


def test_broker_config_listens_on_the_port_for_everyone():
    config = discovery.broker_config(1883)
    assert config["listeners"]["default"]["bind"] == "0.0.0.0:1883"
    auth = config["plugins"]["amqtt.plugins.authentication.AnonymousAuthPlugin"]
    assert auth == {"allow_anonymous": True}


def test_announce_forever_stops_when_told(monkeypatch):
    sent = []

    class FakeSocket:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def setsockopt(self, *args):
            pass

        def sendto(self, packet, target):
            sent.append((json.loads(packet), target))
            stop.set()  # 한 바퀴 보내고 끝

    monkeypatch.setattr(socket, "socket", FakeSocket)
    stop = threading.Event()
    discovery.announce_forever("wo-pi", "차", "192.168.0.5", 1883, stop)
    packet, (host, port) = sent[0]
    assert packet["id"] == "wo-pi" and packet["host"] == "192.168.0.5"
    assert port == protocol.DISCOVERY_PORT
    assert {t[1][0] for t in sent} == {"255.255.255.255", "192.168.0.255"}
