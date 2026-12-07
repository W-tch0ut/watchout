"""사람을 찾아 다가가는 ROS2 노드 (3단계 시험용).

컬러 사진 → HailoPersonDetector → 사람 후보(방향·거리) → PersonApproach → controller/cmd_vel.
앞이 막히면 옆걸음(linear.y)으로 비켜 간다 (#94).
처음에는 서 있고, 시작 명령을 받아야 움직인다. 멈춤 명령은 받는 즉시 0 속도를 보낸다.
바퀴 노드는 #82가 맡으므로 이 노드는 시험할 때만 켜고, 다른 바퀴 노드와 동시에 켜지 않는다.

차 컨테이너(h1-car) 안에서, 뎁스 카메라와 controller 런치를 켠 뒤 실행한다.
(헤일로 설치: sh /home/ubuntu/shared/hailo/install_in_container.sh)

    python3 -m car.approach_node
    ros2 topic pub --once /approach/start std_msgs/msg/Empty   # 출발
    ros2 topic pub --once /approach/stop std_msgs/msg/Empty    # 멈춤

영상은 이 노드 안에서만 쓰고 저장하거나 보내지 않는다.

시험용 가상의 사람: `-p virtual_person_m:=3.0`이면 사람을 찾지 않고 정면 3m에 사람이 있다고 친다.
가구 너머 사람이 잘 안 보일 때 장애물 판단(멈춤·옆걸음·머리 위 장애물)만 시험하려고 쓴다 (#104).
이때 차 앞길에 사람이 서 있으면 다리가 장애물로 잡힌다.
주의: Hiwonder controller는 마지막 속도 명령을 유지한다.
시험할 때는 바퀴를 띄우거나 손으로 잡을 수 있게 한다.
"""

from __future__ import annotations

import math
import signal
import time

import numpy as np
import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import Empty

from car.approach_policy import (
    DEFAULT_ARRIVE_DISTANCE_M,
    DEFAULT_MAX_ANGULAR_RADPS,
    DEFAULT_MAX_LINEAR_MPS,
    ApproachConfig,
    PersonApproach,
)
from car.depth_obstacle import (
    DEFAULT_CAMERA_HEIGHT_M,
    DepthObstacleConfig,
    DepthObstacleSensor,
)
from car.depth_obstacle_node import (
    CAMERA_NS,
    DEPTH_TOPIC,
    INFO_TOPIC,
    QUEUE_DEPTH,
    image_to_depth_mm,
    intrinsics_from_info,
)
from car.obstacle_sensor import ObstacleReading
from car.person_detector import (
    DEFAULT_MIN_SCORE,
    DEFAULT_MODEL_PATH,
    HailoPersonDetector,
    PersonBox,
)
from car.person_target import PersonTarget, make_targets
from car.sidestep import DEFAULT_SIDE_SPEED_MPS, Sidestep, SidestepConfig

RGB_TOPIC = f"{CAMERA_NS}/rgb0/image"
RGB_ENCODING = "bgr8"
CMD_VEL_TOPIC = "controller/cmd_vel"
START_TOPIC = "approach/start"
STOP_TOPIC = "approach/stop"
CONTROL_PERIOD_S = 0.1
# 빠르게 움직일 때도 무슨 일이 있었는지 알 수 있게 자주 남긴다.
LOG_PERIOD_S = 0.2
FINAL_STOP_REPEAT = 3


def image_to_bgr(msg: Image) -> np.ndarray:
    if msg.encoding != RGB_ENCODING:
        raise ValueError(f"unsupported color encoding: {msg.encoding}")
    rows = np.frombuffer(bytes(msg.data), dtype=np.uint8).reshape(msg.height, msg.step)
    return rows[:, : msg.width * 3].reshape(msg.height, msg.width, 3)


class ApproachNode(Node):
    def __init__(self, detector: HailoPersonDetector) -> None:
        super().__init__("approach")
        self._detector = detector
        camera_height = self.declare_parameter("camera_height_m", DEFAULT_CAMERA_HEIGHT_M).value
        self._sensor = DepthObstacleSensor(DepthObstacleConfig(camera_height_m=camera_height))
        self._approach = PersonApproach(
            ApproachConfig(
                arrive_distance_m=self.declare_parameter(
                    "arrive_distance_m", DEFAULT_ARRIVE_DISTANCE_M
                ).value,
                max_linear_mps=self.declare_parameter(
                    "max_linear_mps", DEFAULT_MAX_LINEAR_MPS
                ).value,
                max_angular_radps=self.declare_parameter(
                    "max_angular_radps", DEFAULT_MAX_ANGULAR_RADPS
                ).value,
                max_run_s=self.declare_parameter("max_run_s", 30.0).value,
            ),
            sidestep=Sidestep(
                SidestepConfig(
                    side_speed_mps=self.declare_parameter(
                        "side_speed_mps", DEFAULT_SIDE_SPEED_MPS
                    ).value,
                )
            ),
        )
        self._intrinsics = None
        self._depth_mm: np.ndarray | None = None
        self._rgb: Image | None = None
        self._rgb_stamp = 0.0
        # 0이면 꺼짐. 시험할 때만 켠다.
        self._virtual_person_m = float(self.declare_parameter("virtual_person_m", 0.0).value)
        if self._virtual_person_m > 0:
            self.get_logger().warn(
                f"TEST MODE: virtual person {self._virtual_person_m:.1f} m straight ahead"
            )
        self._last_log = 0.0
        self._cmd_pub = self.create_publisher(Twist, CMD_VEL_TOPIC, 1)
        # 멈춤 구독을 먼저 만든다: 멈춤 명령이 가장 먼저 처리되어야 한다.
        self.create_subscription(Empty, STOP_TOPIC, self._on_stop, 10)
        self.create_subscription(Empty, START_TOPIC, self._on_start, 10)
        self.create_subscription(CameraInfo, INFO_TOPIC, self._on_info, QUEUE_DEPTH)
        self.create_subscription(Image, DEPTH_TOPIC, self._on_depth, QUEUE_DEPTH)
        self.create_subscription(Image, RGB_TOPIC, self._on_rgb, QUEUE_DEPTH)
        self.create_timer(CONTROL_PERIOD_S, self._on_timer)
        self.get_logger().info(f"ready. start: ros2 topic pub --once /{START_TOPIC} ...")

    def _on_stop(self, _msg: Empty) -> None:
        self._approach.stop()
        self._send(0.0, 0.0)
        self.get_logger().warn("stop command received")

    def _on_start(self, _msg: Empty) -> None:
        self._approach.start(time.monotonic())
        self.get_logger().info("start command received")

    def _on_info(self, msg: CameraInfo) -> None:
        if self._intrinsics is None:
            self._intrinsics = intrinsics_from_info(msg)
            self._sensor.set_intrinsics(self._intrinsics)

    def _on_depth(self, msg: Image) -> None:
        if self._intrinsics is None:
            return
        try:
            depth = image_to_depth_mm(msg)
            self._sensor.update(depth, time.monotonic())
        except ValueError as err:
            self.get_logger().error(f"depth frame skipped: {err}")
            return
        self._depth_mm = depth

    def _on_rgb(self, msg: Image) -> None:
        self._rgb = msg
        self._rgb_stamp = time.monotonic()

    def _on_timer(self) -> None:
        now = time.monotonic()
        targets = self._find_people()
        obstacle = self._sensor.latest()
        command = self._approach.update(targets, obstacle, now)
        self._send(command.linear_mps, command.angular_radps, command.side_mps)
        if now - self._last_log >= LOG_PERIOD_S:
            self._last_log = now
            self.get_logger().info(
                f"{_describe(targets)} | {_describe_obstacle(obstacle)} "
                f"| linear {command.linear_mps:.2f} m/s "
                f"side {command.side_mps:+.2f} m/s angular {command.angular_radps:+.2f} rad/s "
                f"| {command.reason}"
            )

    def _find_people(self):
        if self._virtual_person_m > 0:
            return [_virtual_person(self._virtual_person_m)]
        if self._rgb is None or self._depth_mm is None or self._intrinsics is None:
            return []
        try:
            boxes = self._detector.detect(image_to_bgr(self._rgb))
            return make_targets(boxes, self._depth_mm, self._intrinsics, self._rgb_stamp)
        except ValueError as err:
            self.get_logger().error(f"color frame skipped: {err}")
            return []

    def _send(self, linear_mps: float, angular_radps: float, side_mps: float = 0.0) -> None:
        twist = Twist()
        twist.linear.x = float(linear_mps)
        twist.linear.y = float(side_mps)
        twist.angular.z = float(angular_radps)
        self._cmd_pub.publish(twist)

    def stop_now(self) -> None:
        self._approach.stop()
        for _ in range(FINAL_STOP_REPEAT):
            self._send(0.0, 0.0)


def _virtual_person(distance_m: float) -> PersonTarget:
    """시험용: 정면 distance_m에 늘 서 있는 사람. 상자는 기록용 자리 채움."""
    box = PersonBox(x0=0.0, y0=0.0, x1=0.0, y1=0.0, score=1.0)
    return PersonTarget(bearing_rad=0.0, distance_m=distance_m, box=box, stamp=time.monotonic())


def _describe_obstacle(reading: ObstacleReading | None) -> str:
    if reading is None:
        return "obstacle --"
    sides = (reading.left_m, reading.center_m, reading.right_m)
    text = "/".join("--" if d is None else f"{d:.2f}" for d in sides)
    overhead = "--" if reading.overhead is None else f"{reading.overhead.distance_m:.2f}"
    return f"obstacle L/C/R {text} overhead {overhead}"


def _describe(targets) -> str:
    if not targets:
        return "no person"
    parts = []
    for t in targets:
        distance = "--" if t.distance_m is None else f"{t.distance_m:.2f}m"
        parts.append(f"{distance} {math.degrees(t.bearing_rad):+.0f}deg ({t.box.score:.2f})")
    return "people: " + ", ".join(parts)


def _raise_interrupt(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main() -> None:
    # ROS 기본 종료 처리를 끄고 직접 처리한다. 기본 처리는 통신을 먼저 끊어서
    # 종료 직전의 멈춤 명령(0 속도)을 보낼 수 없다.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGINT, _raise_interrupt)
    signal.signal(signal.SIGTERM, _raise_interrupt)
    with HailoPersonDetector(DEFAULT_MODEL_PATH, DEFAULT_MIN_SCORE) as detector:
        node = ApproachNode(detector)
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
