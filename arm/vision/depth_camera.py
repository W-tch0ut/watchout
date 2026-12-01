"""차량 깊이 카메라(Angstrong HP60C)를 ROS2 로 '받아서' 쓰기 + 거리 → 차 기준 위치 계산.

    cam = Ros2DepthCamera().start()        # vision.camera.Camera 와 같은 사용법 → Watcher 에 그대로 넣음
    frame, t = cam.latest()                # 컬러 사진 (BGR)
    depth, t = cam.latest_depth()          # 거리 사진 (mm, 0 = 못 잼)
    cam.stop()

카메라는 차 프로그램이 켠다. 여기서는 토픽을 '구독(받기)' 만 한다 → 차 프로그램과 부딪히지 않음.
ROS2(rclpy)는 자동차 Pi(도커 안)에만 있다. 계산 함수들(box_depth_m · pixel_to_car)은 PC 에서도 시험 가능.

좌표: 카메라 = 앞(z) · 오른쪽(x) · 아래(y) / 차 = 앞(x) · 왼쪽(y) · 위(z), 바닥 = z 0
"""

import math
import threading
import time

import numpy as np

import config


# ── 계산 (PC 에서도 시험 가능) ──────────────────────────────────────────
def intrinsics_from_fov(
    size=config.DEPTH_SIZE, hfov=config.DEPTH_HFOV_DEG, vfov=config.DEPTH_VFOV_DEG
):
    """시야각으로 렌즈 값 짐작 (fx, fy, cx, cy). camera_info 가 오면 그것을 쓴다"""
    w, h = size
    return (
        (w / 2) / math.tan(math.radians(hfov / 2)),
        (h / 2) / math.tan(math.radians(vfov / 2)),
        w / 2,
        h / 2,
    )


def box_depth_m(depth_mm, box, shrink=0.4, min_valid=20):
    """상자 '가운데 부분' 의 거리 (m). 가장자리는 배경이 섞이므로 가운데 40%만, 그중 가운데 값(중앙값).
    못 재면 None (너무 가까움 · 반사 · 검은 물체 등)"""
    h, w = depth_mm.shape[:2]
    x1, y1, x2, y2 = box
    cx, cy, bw, bh = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) * shrink / 2, (y2 - y1) * shrink / 2
    u1, u2 = int(max(0, cx - bw)), int(min(w, cx + bw + 1))
    v1, v2 = int(max(0, cy - bh)), int(min(h, cy + bh + 1))
    patch = depth_mm[v1:v2, u1:u2]
    valid = patch[patch > 0]
    if valid.size < min(min_valid, max(1, patch.size // 4)):
        return None
    d = float(np.median(valid)) / 1000.0
    return d if config.DEPTH_MIN_M <= d <= config.DEPTH_MAX_M else None


def pixel_to_car(u, v, d, K, mount=None):
    """화면 (u, v) 픽셀 + 거리 d (m, 카메라 정면 방향 깊이) → 차 기준 (x 앞, y 왼쪽, z 높이) m"""
    fx, fy, cx, cy = K
    X, Y, Z, pitch_deg = mount or (
        config.DEPTH_CAM_X,
        config.DEPTH_CAM_Y,
        config.DEPTH_CAM_Z,
        config.DEPTH_CAM_PITCH_DEG,
    )
    xc, yc, zc = (u - cx) / fx * d, (v - cy) / fy * d, d  # 카메라 기준 (오른쪽, 아래, 앞)
    p = math.radians(pitch_deg)
    return (
        X + zc * math.cos(p) - yc * math.sin(p),  # 앞
        Y - xc,  # 왼쪽
        Z - zc * math.sin(p) - yc * math.cos(p),
    )  # 높이


def image_to_numpy(msg):
    """sensor_msgs/Image → numpy (cv_bridge 없이). bgr8 · rgb8 → BGR 3채널, 16UC1 · mono16 → uint16"""
    h, w, enc = msg.height, msg.width, msg.encoding
    if enc in ("bgr8", "rgb8"):
        a = (
            np.frombuffer(bytes(msg.data), np.uint8)
            .reshape(h, msg.step)[:, : w * 3]
            .reshape(h, w, 3)
        )
        return np.ascontiguousarray(a[:, :, ::-1] if enc == "rgb8" else a)
    if enc in ("16UC1", "mono16"):
        dt = np.dtype(">u2" if msg.is_bigendian else "<u2")
        a = np.frombuffer(bytes(msg.data), dt).reshape(h, msg.step // 2)[:, :w]
        return a.astype(np.uint16)
    raise ValueError(f"모르는 사진 형식: {enc}")


# ── ROS2 로 받기 (자동차 Pi 에서만) ─────────────────────────────────────
class Ros2DepthCamera:
    def __init__(self):
        self._lock = threading.Lock()
        self._rgb, self._rgb_t = None, 0.0
        self._depth, self._depth_t = None, 0.0
        self.K = intrinsics_from_fov()  # camera_info 가 오면 바뀜
        self.K_from_info = False
        self._node = self._stop_ros = None

    def start(self, timeout=5.0):
        from rclpy.qos import qos_profile_sensor_data  # 최신 사진 위주 (늦은 사진은 버림)
        from sensor_msgs.msg import CameraInfo, Image

        from ros_common import ros_node

        self._node, self._stop_ros = ros_node(
            "mobile_arm_depth_reader"
        )  # 받기만 하는 노드 (보내는 것 없음)
        self._node.create_subscription(
            Image, config.DEPTH_RGB_TOPIC, self._on_rgb, qos_profile_sensor_data
        )
        self._node.create_subscription(
            Image, config.DEPTH_TOPIC, self._on_depth, qos_profile_sensor_data
        )
        self._node.create_subscription(
            CameraInfo, config.DEPTH_INFO_TOPIC, self._on_info, qos_profile_sensor_data
        )
        t0 = time.time()
        while self._rgb is None and time.time() - t0 < timeout:
            time.sleep(0.05)
        if self._rgb is None:
            self.stop()
            raise RuntimeError(
                f"깊이 카메라 사진이 안 옵니다: {config.DEPTH_RGB_TOPIC}\n"
                "  → 차 쪽에서 카메라를 켰는지, ROS_DOMAIN_ID=2 인지, 도커에 --network host 를 줬는지 확인"
            )
        return self

    def _on_rgb(self, msg):
        try:
            img = image_to_numpy(msg)
        except ValueError as e:
            print("컬러 사진 오류:", e)
            return
        with self._lock:
            self._rgb, self._rgb_t = img, time.time()

    def _on_depth(self, msg):
        try:
            img = image_to_numpy(msg)
        except ValueError as e:
            print("거리 사진 오류:", e)
            return
        with self._lock:
            self._depth, self._depth_t = img, time.time()

    def _on_info(self, msg):
        k = list(msg.k)
        if k[0] > 0 and k[4] > 0:
            self.K, self.K_from_info = (k[0], k[4], k[2], k[5]), True

    def latest(self):
        """Camera 와 같은 모양: (컬러 사진, 받은 시각)"""
        with self._lock:
            return (None if self._rgb is None else self._rgb.copy()), self._rgb_t

    def latest_depth(self):
        with self._lock:
            return self._depth, self._depth_t

    def stop(self):
        if self._stop_ros is not None:
            self._stop_ros()
            self._stop_ros = None
