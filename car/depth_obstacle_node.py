"""차의 뎁스 카메라를 DepthObstacleSensor에 연결하는 ROS2 노드.

카메라 토픽을 받아 장애물 거리를 계산하고, 1초에 두 번 화면(로그)에 보여준다.
주행 명령은 보내지 않는다. 멈추기·피하기는 다음 단계에서 이 값을 써서 만든다.

차 컨테이너(h1-car) 안에서, 뎁스 카메라를 켠 뒤 실행한다.

    python3 -m car.depth_obstacle_node --ros-args -p camera_height_m:=0.12
"""

from __future__ import annotations

import time

import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CameraInfo, Image

from car.depth_obstacle import (
    DEFAULT_CAMERA_HEIGHT_M,
    DEFAULT_CAMERA_PITCH_DEG,
    CameraIntrinsics,
    DepthObstacleConfig,
    DepthObstacleSensor,
    depth_from_buffer,
)

CAMERA_NS = "/ascamera/camera_publisher"
DEPTH_TOPIC = f"{CAMERA_NS}/depth0/image_raw"
INFO_TOPIC = f"{CAMERA_NS}/depth0/camera_info"
DEPTH_ENCODINGS = ("16UC1", "mono16")
LOG_PERIOD_S = 0.5
QUEUE_DEPTH = 1


def image_to_depth_mm(msg: Image) -> np.ndarray:
    """ROS 거리 사진 메시지를 (높이, 너비) uint16 배열(mm)로 바꾼다."""
    if msg.encoding not in DEPTH_ENCODINGS:
        raise ValueError(f"unsupported depth encoding: {msg.encoding}")
    return depth_from_buffer(
        bytes(msg.data), msg.width, msg.height, msg.step, bool(msg.is_bigendian)
    )


def intrinsics_from_info(msg: CameraInfo) -> CameraIntrinsics:
    k = msg.k
    return CameraIntrinsics(width=msg.width, height=msg.height, fx=k[0], fy=k[4], cx=k[2], cy=k[5])


def _fmt(distance_m: float | None) -> str:
    return "  --  " if distance_m is None else f"{distance_m:5.2f}m"


class DepthObstacleNode(Node):
    def __init__(self) -> None:
        super().__init__("depth_obstacle")
        config = DepthObstacleConfig(
            camera_height_m=self.declare_parameter(
                "camera_height_m", DEFAULT_CAMERA_HEIGHT_M
            ).value,
            camera_pitch_deg=self.declare_parameter(
                "camera_pitch_deg", DEFAULT_CAMERA_PITCH_DEG
            ).value,
        )
        self._sensor = DepthObstacleSensor(config)
        self._last_log = 0.0
        self.create_subscription(CameraInfo, INFO_TOPIC, self._on_info, QUEUE_DEPTH)
        self.create_subscription(Image, DEPTH_TOPIC, self._on_depth, QUEUE_DEPTH)

    def _on_info(self, msg: CameraInfo) -> None:
        if not self._sensor.has_intrinsics:
            self._sensor.set_intrinsics(intrinsics_from_info(msg))

    def _on_depth(self, msg: Image) -> None:
        if not self._sensor.has_intrinsics:
            return
        try:
            reading = self._sensor.update(image_to_depth_mm(msg), time.monotonic())
        except ValueError as err:
            self.get_logger().error(f"depth frame skipped: {err}")
            return
        if reading.stamp - self._last_log >= LOG_PERIOD_S:
            self._last_log = reading.stamp
            self.get_logger().info(
                f"left {_fmt(reading.left_m)} | center {_fmt(reading.center_m)} | "
                f"right {_fmt(reading.right_m)} | unknown {reading.unknown_ratio:4.0%}"
            )


def main() -> None:
    rclpy.init()
    node = DepthObstacleNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
