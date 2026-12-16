"""손목 카메라로 바닥 물건 찾기 확인 (바퀴·팔 명령 없음, 사진 저장 안 함).

사용: python3 obj_wrist.py [초] [최소 점수]
팔 서비스가 보내는 /arm/wrist_cam/image/compressed 에서 헤일로 YOLOv8s(COCO)로 물건을 찾고,
상자를 그린 화면을 /pose_watch/image 로 보낸다 (상황판 "관절 화면" 칸).
"""

import sys
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage, Image

from car.person_detector import HailoPersonDetector, Letterbox, _to_image

WRIST_TOPIC = "/arm/wrist_cam/image/compressed"
VIEW_TOPIC = "/pose_watch/image"
DEFAULT_DURATION = 600.0
MIN_SCORE = 0.3  # 혼자 실행할 때 기본값. 다른 프로그램이 불러 쓰면 ObjectDetector(min_score=...)
# COCO 번호 → 이름 (팀 grab 대상과 시험용 곰인형)
CLASSES = {
    0: "person",
    39: "bottle",
    41: "cup",
    65: "remote",
    67: "cell phone",
    73: "book",
    77: "teddy bear",
}


class ObjectDetector(HailoPersonDetector):
    def detect_objects(self, bgr):
        h, w = bgr.shape[:2]
        lb = Letterbox.fit(w, h, self._model_width, self._model_height)
        nw, nh = int(w * lb.scale), int(h * lb.scale)
        canvas = np.zeros((self._model_height, self._model_width, 3), np.uint8)
        canvas[:nh, :nw] = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), (nw, nh))
        per_class = next(
            iter(self._pipeline.infer({self._input_name: canvas[np.newaxis]}).values())
        )[0]
        found = []
        for cid, name in CLASSES.items():
            if cid >= len(per_class):
                continue
            for y0, x0, y1, x1, score in np.asarray(per_class[cid], np.float32).reshape(-1, 5):
                if score >= self._min_score:
                    box = (
                        _to_image(x0, lb.model_width, lb.scale, w),
                        _to_image(y0, lb.model_height, lb.scale, h),
                        _to_image(x1, lb.model_width, lb.scale, w),
                        _to_image(y1, lb.model_height, lb.scale, h),
                    )
                    found.append((name, float(score), box))
        return found


class Watch(Node):
    def __init__(self, det):
        super().__init__("obj_wrist")
        self.det, self.jpeg, self.n = det, None, 0
        self.create_subscription(
            CompressedImage, WRIST_TOPIC, lambda m: setattr(self, "jpeg", bytes(m.data)), 1
        )
        self.view = self.create_publisher(Image, VIEW_TOPIC, 1)
        self.create_timer(0.3, self.tick)

    def tick(self):
        if self.jpeg is None:
            print("waiting wrist camera (camera on?)", flush=True)
            return
        bgr = cv2.imdecode(np.frombuffer(self.jpeg, np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return
        found = self.det.detect_objects(bgr)
        img = bgr.copy()
        for name, score, (x0, y0, x1, y1) in found:
            cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (0, 200, 255), 2)
            cv2.putText(
                img,
                f"{name} {score:.2f}",
                (int(x0), max(int(y0) - 5, 15)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 200, 255),
                2,
            )
        m = Image()
        m.height, m.width = img.shape[:2]
        m.encoding, m.step = "bgr8", img.shape[1] * 3
        m.data = img.tobytes()
        self.view.publish(m)
        self.n += 1
        if self.n % 3 == 0:
            h, w = bgr.shape[:2]
            items = ", ".join(
                f"{n} {s:.2f} @({(b[0] + b[2]) / 2:.0f},{(b[1] + b[3]) / 2:.0f})"
                f" {b[2] - b[0]:.0f}x{b[3] - b[1]:.0f}"
                for n, s, b in found
            )
            print(f"[{w}x{h}] {items or '없음'}", flush=True)


def main():
    # 명령줄 인자는 혼자 실행할 때만 읽는다 (불러 쓰는 프로그램의 인자와 섞이지 않게)
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DURATION
    min_score = float(sys.argv[2]) if len(sys.argv) > 2 else MIN_SCORE
    rclpy.init()
    with ObjectDetector(min_score=min_score) as det:
        node = Watch(det)
        end = time.monotonic() + duration
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.1)
        node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
