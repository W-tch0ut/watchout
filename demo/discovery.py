"""차 찾기 방송·주소·내장 브로커 설정 (#34, #214).

PC 데모카(`demo/car.py`)와 실제 차 노드(`car/watchout_car_node.py`)가
같은 방식으로 폰에 자기를 알린다.
전에는 두 파일에 같은 코드가 따로 있었다. 차 노드도 이것을 쓰게 바꾸는 것은 차 담당(#218).
"""

from __future__ import annotations

import socket
import threading

from demo import protocol


def local_ip() -> str:
    """같은 Wi-Fi에서 보이는 이 기기의 주소. (실제로 패킷을 보내지는 않는다)"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]


def subnet_broadcast(host: str) -> str:
    """집 공유기는 보통 /24라서 끝자리만 255로 바꾼 주소에도 보낸다."""
    return ".".join(host.split(".")[:3]) + ".255"


def announce_forever(car_id: str, name: str, host: str, port: int, stop: threading.Event) -> None:
    """폰 앱이 찾을 수 있게 1초마다 UDP로 방송한다 ([stop]이 켜질 때까지)."""
    packet = protocol.discovery(car_id, name, host, port).encode("utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while not stop.is_set():
            for target in ("255.255.255.255", subnet_broadcast(host)):
                try:
                    s.sendto(packet, (target, protocol.DISCOVERY_PORT))
                except OSError:
                    pass  # 네트워크가 잠깐 없을 때. 1초 뒤 다시
            stop.wait(1.0)


def broker_config(port: int) -> dict:
    """amqtt 내장 브로커 설정 (mosquitto가 없는 PC·차에서). 아무나 접속 가능."""
    return {
        "listeners": {"default": {"type": "tcp", "bind": f"0.0.0.0:{port}"}},
        "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
    }
