"""자세 모델 값 보기 (#46 쓰러짐 판단 입력 확인). 차를 움직이지 않는다.

차 컨테이너에서 켜고 카메라 앞에서 서기·앉기·눕기를 하며 화면 숫자를 본다:

    python3 -m car.pose_check                 # 차 카메라 (rgb0)
    python3 -m car.pose_check --source wrist  # 팔 손목 카메라 (팔 서비스에서 camera on 필요)

한 줄에 한 장: 찾은 사람 수, 가장 점수 높은 사람의 점수·상자 가로/세로·관절 몇 개를 믿는지,
쓰러짐 판단(FallJudge)이 본 자세(누움·서 있음/앉음·모름)와 무엇으로 봤는지(몸 기울기·상자).
서면 "서있음/앉음 tilt 0~30°", 누우면 "누움 tilt 60° 이상"이나 "누움 box 2.0 이상"이 나와야 한다.

헤일로는 한 프로그램만 열 수 있다. 차 노드가 이리 와·사람 다가가기 중이면 열리지 않는다.
속도 명령은 보내지 않는다. 사진은 저장하지 않고 숫자만 화면에 찍는다.
"""

from __future__ import annotations

import argparse
import threading
import time

from car.fall_judge import FallJudgeConfig, PoseObservation, Posture, read_posture

CAR_COLOR_TOPIC = "/ascamera/camera_publisher/rgb0/image"
WRIST_TOPIC = "/arm/wrist_cam/image/compressed"
PERIOD_S = 0.2
POSTURE_NAMES = {Posture.LYING: "누움", Posture.UPRIGHT: "서있음/앉음", Posture.UNKNOWN: "모름"}


def describe_people(people: list[PoseObservation], config: FallJudgeConfig) -> str:
    """찾은 사람들 → 화면 한 줄 (ROS 없이 테스트한다)."""
    if not people:
        return "사람 0"
    best = max(people, key=lambda p: p.score)
    trusted = (
        0 if best.keypoints is None else int((best.keypoints[:, 2] >= config.min_keypoint).sum())
    )
    ratio = best.width / best.height if best.height > 0 else float("inf")
    reading = read_posture(best, config)
    value = "-" if reading.value is None else f"{reading.value:.1f}"
    return (
        f"사람 {len(people)}  점수 {best.score:.2f}  가로/세로 {ratio:.2f}  관절 {trusted}/17  "
        f"→ {POSTURE_NAMES[reading.posture]} ({reading.method} {value})"
    )


def main() -> None:
    p = argparse.ArgumentParser(description="자세 모델 값 보기 (차를 움직이지 않음)")
    p.add_argument("--source", choices=("car", "wrist"), default="car")
    p.add_argument("--model", default=None, help="자세 모델 .hef (기본 yolov8s_pose_h8)")
    args = p.parse_args()

    import cv2
    import numpy as np
    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.node import Node
    from sensor_msgs.msg import CompressedImage, Image

    from car.fall_check import bgr_from_buffer
    from car.pose_detector import DEFAULT_POSE_MODEL_PATH, HailoPoseDetector

    latest: dict = {"frame": None}
    lock = threading.Lock()

    def on_image(msg: Image) -> None:
        frame = bgr_from_buffer(bytes(msg.data), msg.width, msg.height, msg.step, msg.encoding)
        with lock:
            latest["frame"] = frame

    def on_compressed(msg: CompressedImage) -> None:
        frame = cv2.imdecode(np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_COLOR)
        with lock:
            latest["frame"] = frame

    rclpy.init()
    node = Node("pose_check")
    if args.source == "car":
        node.create_subscription(Image, CAR_COLOR_TOPIC, on_image, 1)
    else:
        node.create_subscription(CompressedImage, WRIST_TOPIC, on_compressed, 1)

    def spin() -> None:
        try:
            rclpy.spin(node)
        except ExternalShutdownException:
            pass  # Ctrl+C로 rclpy가 먼저 끝냄

    threading.Thread(target=spin, daemon=True).start()
    config = FallJudgeConfig()
    print(f"보는 카메라: {args.source}. Ctrl+C로 끝")
    try:
        with HailoPoseDetector(args.model or DEFAULT_POSE_MODEL_PATH) as detector:
            while True:
                time.sleep(PERIOD_S)
                with lock:
                    frame, latest["frame"] = latest["frame"], None
                if frame is None:
                    continue  # 새 사진 없음
                people = detector.detect(frame, time.monotonic())
                print(describe_people(people, config), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()  # Ctrl+C면 rclpy가 이미 끝냈다


if __name__ == "__main__":
    main()
