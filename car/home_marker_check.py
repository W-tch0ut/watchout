"""집 마커·자이로 값 보기 (하우스 후면주차 시험, #142). 차를 움직이지 않는다.

차 컨테이너에서 켜 두고, 차를 손으로 옮기거나 돌리면서 화면 숫자를 본다:

    python3 -m car.home_marker_check

- 마커: 0.5초마다 최근 1초 동안 본 마커로 "집 기준 차 위치"(주차 자리에서 앞 x, 좌우 y, 각도)를
  평균과 흔들림(±)으로 보여 준다. 차를 입구 지점(벽 앞 0.70m)에 벽을 보게 놓으면
  x ≈ 0.50, y ≈ 0, 각도 ≈ 180° 가 나와야 한다. 사진이 안 오거나 못 읽으면 그 까닭을 보여 준다.
  이 줄은 마커 각도까지 쓴 값이라 좌우가 크게 튈 수 있다 (8cm 마커는 각도가 ±8°씩 튐).
- 주행: 실제 집 가기가 쓰는 값. 방향은 자이로를 믿고(켤 때 차가 벽을 똑바로 본다고 침),
  마커로는 위치만 구한다. 이 줄의 좌우가 안정적이어야 한다.
- 자이로: 켠 뒤로 /imu z를 더한 각도. 차를 손으로 **왼쪽(반시계)** 90° 돌리면 +90° 근처가
  나와야 한다 (−90°면 노드를 --imu-yaw-sign -1 로 켠다).

속도 명령(/controller/cmd_vel)은 보내지 않으므로 다른 노드가 켜져 있어도 된다.
사진은 저장하지 않고 숫자만 화면에 찍는다.
"""

from __future__ import annotations

import argparse
import math
import statistics
import time
from collections import deque
from dataclasses import dataclass

from car.home_marker import MarkerLookStats
from car.home_return import DEFAULT_DOCK_GAP_M, HomeTracker
from car.overhead_memory import Pose

WINDOW_S = 1.0
PRINT_PERIOD_S = 0.5


@dataclass(frozen=True)
class PoseSpread:
    """최근 값들의 평균과 흔들림 (표준편차)."""

    count: int
    x: float
    y: float
    theta_deg: float
    y_sd: float
    theta_sd_deg: float


class PoseWindow:
    """최근 window_s초 동안 마커로 잰 집 기준 위치를 모은다. ROS 없이 테스트한다."""

    def __init__(self, window_s: float = WINDOW_S) -> None:
        self._window_s = window_s
        self._items: deque[tuple[float, Pose]] = deque()

    def add(self, stamp: float, pose: Pose) -> None:
        self._items.append((stamp, pose))

    def spread(self, now: float) -> PoseSpread | None:
        while self._items and now - self._items[0][0] > self._window_s:
            self._items.popleft()
        if not self._items:
            return None
        poses = [p for _, p in self._items]
        # 각도는 ±180° 경계에서 평균이 깨지지 않게 첫 값 기준으로 펴서 평균 낸다
        base = poses[0].theta
        thetas = [
            base + math.atan2(math.sin(p.theta - base), math.cos(p.theta - base)) for p in poses
        ]
        ys = [p.y for p in poses]
        mean_theta = statistics.fmean(thetas)
        return PoseSpread(
            count=len(poses),
            x=statistics.fmean(p.x for p in poses),
            y=statistics.fmean(ys),
            theta_deg=math.degrees(math.atan2(math.sin(mean_theta), math.cos(mean_theta))),
            y_sd=statistics.pstdev(ys),
            theta_sd_deg=math.degrees(statistics.pstdev(thetas)),
        )


def marker_line(spread: PoseSpread | None, stats: MarkerLookStats) -> str:
    """화면 한 줄. 좌우는 벽(마커)을 바라보는 사람 기준 (집 기준 +y = 벽을 볼 때 오른쪽)."""
    if spread is None:
        return f"marker: 안 보임 ({stats.summary()})"
    side = "오른쪽" if spread.y > 0 else "왼쪽"
    return (
        f"marker: 앞 x={spread.x:+.2f}m  {side} {abs(spread.y) * 100:.1f}cm"
        f" (±{spread.y_sd * 100:.1f})  각도 {spread.theta_deg:+.1f}° (±{spread.theta_sd_deg:.1f})"
        f"  [{spread.count}장]"
    )


def drive_line(spread: PoseSpread | None) -> str:
    """주행이 쓰는 값 (방향은 자이로, 위치만 마커)."""
    if spread is None:
        return "주행: -"
    side = "오른쪽" if spread.y > 0 else "왼쪽"
    return (
        f"주행: 앞 x={spread.x:+.2f}m  {side} {abs(spread.y) * 100:.1f}cm"
        f" (±{spread.y_sd * 100:.1f})  (방향은 자이로)"
    )


def frame_line(size: tuple[int, int], encoding: str, brightness: float, rejected: int) -> str:
    """마지막 사진 정보. 마커가 안 보일 때 까닭을 좁힌다.

    - 밝기가 40 아래면 너무 어둡다, 230 위면 너무 밝다(반사).
    - 네모 후보가 있는데 마커로 못 읽으면: 흐리거나, 너무 작거나(멀다), 다른 종류 마커다.
    """
    w, h = size
    note = f"사진 {w}x{h} {encoding}, 밝기 {brightness:.0f}, 네모 후보 {rejected}개"
    if brightness < 40:
        note += " → 너무 어두워요"
    elif brightness > 230:
        note += " → 너무 밝아요(반사)"
    elif rejected:
        note += " → 네모는 보이는데 못 읽어요 (흐림·너무 작음·기울어짐)"
    return note


def gyro_line(angle_rad: float | None) -> str:
    if angle_rad is None:
        return "gyro: /imu 안 옴"
    return f"gyro: 켠 뒤로 {math.degrees(angle_rad):+.0f}° (왼쪽 +)"


def main() -> None:  # pragma: no cover - 차에서만 돈다
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image, Imu

    from car.depth_obstacle import DEFAULT_CAMERA_PITCH_DEG
    from car.depth_obstacle_node import QUEUE_DEPTH, intrinsics_from_info
    from car.fall_check import bgr_from_buffer
    from car.home_marker import DEFAULT_MARKER_ID, DEFAULT_MARKER_SIZE_M, MarkerDetector
    from car.watchout_car_node import (
        COLOR_INFO_TOPIC,
        COLOR_TOPIC,
        DEFAULT_LENS_X_M,
        IMU_TOPIC,
    )

    p = argparse.ArgumentParser(description="집 마커·자이로 값 보기 (차를 움직이지 않음)")
    p.add_argument("--lens-x-m", type=float, default=DEFAULT_LENS_X_M)
    p.add_argument("--camera-pitch-deg", type=float, default=DEFAULT_CAMERA_PITCH_DEG)
    p.add_argument("--home-dock-gap-m", type=float, default=DEFAULT_DOCK_GAP_M)
    p.add_argument("--marker-id", type=int, default=DEFAULT_MARKER_ID)
    p.add_argument("--marker-size-m", type=float, default=DEFAULT_MARKER_SIZE_M)
    args = p.parse_args()

    class MarkerCheck(Node):
        def __init__(self) -> None:
            super().__init__("home_marker_check")
            self.detector = MarkerDetector(
                marker_id=args.marker_id,
                marker_size_m=args.marker_size_m,
                lens_x_m=args.lens_x_m,
                camera_pitch_deg=args.camera_pitch_deg,
            )
            self.tracker = HomeTracker(dock_gap_m=args.home_dock_gap_m)
            self.window = PoseWindow()
            self.drive_window = PoseWindow()
            self.stats = MarkerLookStats()
            self.info = None
            self.frame_note = ""
            self.last_frame = 0.0
            self.yaw: float | None = None
            self.yaw_at = 0.0
            self.create_subscription(CameraInfo, COLOR_INFO_TOPIC, self.on_info, QUEUE_DEPTH)
            self.create_subscription(Image, COLOR_TOPIC, self.on_color, QUEUE_DEPTH)
            self.create_subscription(Imu, IMU_TOPIC, self.on_imu, qos_profile_sensor_data)
            self.create_timer(PRINT_PERIOD_S, self.on_print)

        def on_info(self, msg: CameraInfo) -> None:
            if self.info is None:
                self.info = intrinsics_from_info(msg)

        def on_color(self, msg: Image) -> None:
            now = time.monotonic()
            if now - self.last_frame < 0.1:
                return
            self.last_frame = now
            if self.info is None:
                self.stats.no_info += 1
                return
            try:
                frame = bgr_from_buffer(
                    bytes(msg.data), msg.width, msg.height, msg.step, msg.encoding
                )
                sighting = self.detector.detect(frame, self.info, now)
            except Exception as err:  # 화면에 까닭만 보여 준다
                self.stats.errors += 1
                self.stats.last_error = str(err)
                return
            self.stats.frames += 1
            d = self.detector
            self.frame_note = frame_line(
                d.seen_size, msg.encoding, d.seen_brightness, d.seen_rejected
            )
            others = (i for i in self.detector.seen_ids if i != self.detector.marker_id)
            self.stats.other_ids.update(others)
            if self.detector.seen_mirrored:
                self.stats.mirrored += 1
            if sighting is not None:
                self.stats.found += 1
                self.window.add(now, self.tracker.pose_from_marker(sighting))
                # 켤 때 벽을 똑바로 봤다고 치고(π), 그 뒤로는 자이로로 돈 만큼
                theta = math.pi + (self.yaw or 0.0)
                self.drive_window.add(now, self.tracker.position_from_marker(sighting, theta))

        def on_imu(self, msg: Imu) -> None:
            now = time.monotonic()
            if self.yaw is None:
                self.yaw = 0.0
            elif now - self.yaw_at < 0.2:
                self.yaw += msg.angular_velocity.z * (now - self.yaw_at)
            self.yaw_at = now

        def on_print(self) -> None:
            now = time.monotonic()
            print(marker_line(self.window.spread(now), self.stats), flush=True)
            print("  " + drive_line(self.drive_window.spread(now)), flush=True)
            print("  " + gyro_line(self.yaw), flush=True)
            if self.frame_note:
                print("  " + self.frame_note, flush=True)

    rclpy.init()
    node = MarkerCheck()
    print("집 마커·자이로 보기: Ctrl+C로 끝. 차는 움직이지 않습니다.", flush=True)
    print("켤 때 차가 벽(마커)을 똑바로 보게 놓아 주세요 (주행 줄의 기준 방향).", flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
