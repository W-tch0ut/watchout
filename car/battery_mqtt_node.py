"""차 배터리 전압을 MQTT로 알리는 작은 ROS2 노드 (OLED 얼굴 오른쪽 위 배터리 표시).

바퀴 보드 프로그램(ros_robot_controller)이 ROS에 내보내는 배터리 전압(std_msgs/UInt16, mV)을 듣고,
10초마다 watchout/cars/{id}/battery 로 {"mv": 7820, "percent": 64}를 보낸다.
OLED 프로그램은 도커 밖이라 ROS를 못 들어서 이 다리가 필요하다. 차 노드·바퀴는 건드리지 않는다.

차 컨테이너(h1-car) 안에서 controller 런치를 켠 뒤:

    python3 -m car.battery_mqtt_node [--topic /ros_robot_controller/battery]

MQTT 아이디·비밀번호는 환경변수 WATCHOUT_MQTT_USER·PASS (#135, 자동 실행은 mqtt.env를 읽음).
"""

from __future__ import annotations

import argparse
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import UInt16

from car.battery import BatteryReporter
from demo import protocol

BATTERY_TOPIC = "/ros_robot_controller/battery"
CHECK_PERIOD_S = 1.0


class BatteryMqttNode(Node):
    def __init__(self, client, car_id: str, topic: str) -> None:
        super().__init__("watchout_battery")
        self._client = client
        self._car_id = car_id
        self._reporter = BatteryReporter()
        self.create_subscription(UInt16, topic, self._on_battery, 10)
        self.create_timer(CHECK_PERIOD_S, self._on_timer)
        self.get_logger().info(f"listening {topic} -> {protocol.battery_topic(car_id)}")

    def _on_battery(self, msg: UInt16) -> None:
        self._reporter.on_voltage(msg.data)

    def _on_timer(self) -> None:
        value = self._reporter.due(time.monotonic())
        if value is None:
            return
        mv, percent = value
        # 지난 배터리 값은 쓸모없어 QoS 0, retained 아님
        self._client.publish(protocol.battery_topic(self._car_id), protocol.battery(mv, percent))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="차 배터리 → MQTT (OLED 표시용)")
    p.add_argument("--id", default="wo-pi", help="차 id")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--topic", default=BATTERY_TOPIC, help="ROS 배터리 토픽 (UInt16, mV)")
    args = p.parse_args(argv)

    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"battery-{args.id}")
    protocol.use_mqtt_login(client)
    client.connect_async(args.mqtt_host, args.mqtt_port, keepalive=30)
    client.loop_start()  # 끊기면 paho가 다시 붙는다

    rclpy.init()
    node = BatteryMqttNode(client, args.id, args.topic)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
