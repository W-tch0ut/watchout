"""앞으로 가다가 장애물 앞에서 멈추는 ROS2 노드 (2단계 시험용).

뎁스 카메라 → DepthObstacleSensor → ForwardDrive → controller/cmd_vel(Twist).
처음에는 서 있고, 시작 명령을 받아야 움직인다. 멈춤 명령은 받는 즉시 0 속도를 보낸다.

차 컨테이너(h1-car) 안에서, 뎁스 카메라와 controller 런치를 켠 뒤 실행한다.

    python3 -m car.obstacle_stop_node --ros-args -p max_speed_mps:=0.15
    ros2 topic pub --once /obstacle_stop/start std_msgs/msg/Empty   # 출발
    ros2 topic pub --once /obstacle_stop/stop std_msgs/msg/Empty    # 멈춤

주의: Hiwonder controller는 마지막 속도 명령을 계속 유지한다. 이 노드가 갑자기 죽으면
(전원·강제 종료) 차가 계속 갈 수 있으니, 시험할 때는 바퀴를 띄우거나 손으로 잡을 수 있게 한다.
"""

from __future__ import annotations

import signal
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import Empty

from car.depth_obstacle import (
    DEFAULT_CAMERA_HEIGHT_M,
    DEFAULT_CAMERA_PITCH_DEG,
    DepthObstacleConfig,
    DepthObstacleSensor,
)
from car.depth_obstacle_node import (
    DEPTH_TOPIC,
    INFO_TOPIC,
    QUEUE_DEPTH,
    image_to_depth_mm,
    intrinsics_from_info,
)
from car.forward_drive import DEFAULT_MAX_RUN_S, DEFAULT_SPEED_MPS, ForwardDrive

CMD_VEL_TOPIC = "controller/cmd_vel"
START_TOPIC = "obstacle_stop/start"
STOP_TOPIC = "obstacle_stop/stop"
CONTROL_PERIOD_S = 0.1  # 1초에 10번 속도 명령을 보낸다
LOG_PERIOD_S = 0.5
FINAL_STOP_REPEAT = 3


class ObstacleStopNode(Node):
    def __init__(self) -> None:
        super().__init__("obstacle_stop")
        config = DepthObstacleConfig(
            camera_height_m=self.declare_parameter(
                "camera_height_m", DEFAULT_CAMERA_HEIGHT_M
            ).value,
            camera_pitch_deg=self.declare_parameter(
                "camera_pitch_deg", DEFAULT_CAMERA_PITCH_DEG
            ).value,
        )
        self._sensor = DepthObstacleSensor(config)
        self._drive = ForwardDrive(
            max_speed_mps=self.declare_parameter("max_speed_mps", DEFAULT_SPEED_MPS).value,
            max_run_s=self.declare_parameter("max_run_s", DEFAULT_MAX_RUN_S).value,
        )
        self._last_log = 0.0
        self._cmd_pub = self.create_publisher(Twist, CMD_VEL_TOPIC, 1)
        # 멈춤 구독을 먼저 만든다: 멈춤 명령이 가장 먼저 처리되어야 한다.
        self.create_subscription(Empty, STOP_TOPIC, self._on_stop, 10)
        self.create_subscription(Empty, START_TOPIC, self._on_start, 10)
        self.create_subscription(CameraInfo, INFO_TOPIC, self._on_info, QUEUE_DEPTH)
        self.create_subscription(Image, DEPTH_TOPIC, self._on_depth, QUEUE_DEPTH)
        self.create_timer(CONTROL_PERIOD_S, self._on_timer)
        self.get_logger().info(f"ready. start: ros2 topic pub --once /{START_TOPIC} ...")

    def _on_stop(self, _msg: Empty) -> None:
        self._drive.stop()
        self._send(0.0)
        self.get_logger().warn("stop command received")

    def _on_start(self, _msg: Empty) -> None:
        self._drive.start(time.monotonic())
        self.get_logger().info("start command received")

    def _on_info(self, msg: CameraInfo) -> None:
        if not self._sensor.has_intrinsics:
            self._sensor.set_intrinsics(intrinsics_from_info(msg))

    def _on_depth(self, msg: Image) -> None:
        if not self._sensor.has_intrinsics:
            return
        try:
            self._sensor.update(image_to_depth_mm(msg), time.monotonic())
        except ValueError as err:
            self.get_logger().error(f"depth frame skipped: {err}")

    def _on_timer(self) -> None:
        now = time.monotonic()
        reading = self._sensor.latest()
        command = self._drive.update(reading, now)
        self._send(command.speed_mps)
        if now - self._last_log >= LOG_PERIOD_S:
            self._last_log = now
            center = (
                "--" if reading is None or reading.center_m is None else f"{reading.center_m:.2f}m"
            )
            self.get_logger().info(
                f"center {center} | speed {command.speed_mps:.2f} m/s | {command.reason}"
            )

    def _send(self, speed_mps: float) -> None:
        twist = Twist()
        twist.linear.x = float(speed_mps)
        self._cmd_pub.publish(twist)

    def stop_now(self) -> None:
        self._drive.stop()
        for _ in range(FINAL_STOP_REPEAT):
            self._send(0.0)


def _raise_interrupt(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main() -> None:
    # ROS 기본 종료 처리를 끄고 직접 처리한다. 기본 처리는 통신을 먼저 끊어서
    # 종료 직전의 멈춤 명령(0 속도)을 보낼 수 없다.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGINT, _raise_interrupt)
    signal.signal(signal.SIGTERM, _raise_interrupt)
    node = ObstacleStopNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.stop_now()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
