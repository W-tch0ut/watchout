"""속도 명령이 끊기면 차를 멈추는 감시 ROS2 노드 (#90).

/controller/cmd_vel과 /cmd_vel(둘 다 Hiwonder controller가 받아 바퀴로 보냄)을 지켜본다.
움직이라는 명령이 오다가 0.5초 동안 아무 명령도 없으면 /controller/cmd_vel로 0 속도를 보낸다.
정상 노드는 움직이는 동안 0.1초마다 보내므로 평소에는 아무것도 보내지 않는다.

차 컨테이너(h1-car) 안에서 controller 런치를 켠 뒤, 차를 쓰는 동안 계속 켜 둔다.

    python3 -m car.cmd_vel_watchdog_node

감시하지 않는 것: 바퀴 보드에 직접 보내는 /ros_robot_controller/set_motor.
"""

from __future__ import annotations

import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node

from car.cmd_vel_watchdog import DEFAULT_TIMEOUT_S, CmdVelWatchdog, WatchdogConfig, is_moving

CONTROLLER_TOPIC = "/controller/cmd_vel"
APP_TOPIC = "/cmd_vel"
# 제한 시간보다 충분히 자주 확인해야 늦게 멈추지 않는다.
CHECK_PERIOD_S = 0.05
# 메시지 하나가 빠져도 멈추도록 여러 번 보낸다.
STOP_REPEAT = 3


class CmdVelWatchdogNode(Node):
    def __init__(self) -> None:
        super().__init__("cmd_vel_watchdog")
        timeout = self.declare_parameter("timeout_s", DEFAULT_TIMEOUT_S).value
        self._dog = CmdVelWatchdog(WatchdogConfig(timeout_s=timeout))
        self._stop_pub = self.create_publisher(Twist, CONTROLLER_TOPIC, 1)
        # 큐를 크게 잡아 명령이 몰려도 놓치지 않는다. 자기가 보낸 0도 받아서 "멈춤"으로 기록된다.
        self.create_subscription(Twist, CONTROLLER_TOPIC, self._on_command, 10)
        self.create_subscription(Twist, APP_TOPIC, self._on_command, 10)
        self.create_timer(CHECK_PERIOD_S, self._on_timer)
        self.get_logger().info(f"watching {CONTROLLER_TOPIC}, {APP_TOPIC} (timeout {timeout}s)")

    def _on_command(self, msg: Twist) -> None:
        moving = is_moving(msg.linear.x, msg.linear.y, msg.angular.z)
        self._dog.on_command(moving, time.monotonic())

    def _on_timer(self) -> None:
        if not self._dog.check(time.monotonic()):
            return
        for _ in range(STOP_REPEAT):
            self._stop_pub.publish(Twist())
        self.get_logger().warn(f"no speed command for a while -> sent stop (#{self._dog.trips})")


def main() -> None:
    rclpy.init()
    node = CmdVelWatchdogNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
