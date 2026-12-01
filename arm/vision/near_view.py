"""근접 모드: 손목을 숙여 차 앞 바닥을 내려다보고, 화면 속 물체를 '바닥 위 위치 (cm)' 로 바꾼다.

카메라가 손목에 달려 있어서 팔이 움직이면 보는 자리가 바뀐다 → 관절 각도로 카메라 위치 · 방향을 계산하고,
화면 속 점에서 나가는 '시선' 이 바닥과 만나는 점을 구한다. 그래서 손목을 어떤 각도로 숙여도 같은 계산이 통한다.

    cam = WristCam()                                   # 렌즈 값 (체스판 보정 파일 또는 대략값)
    goals = near_pose_goals()                          # 바닥 보기 자세 (서보 목표)
    xy = cam.pixel_to_floor(u, v, q_deg)               # 화면 (u, v) → 팔 기준 바닥 (x, y) m

좌표 (팔 받침 기준, m): x = 앞, y = 왼쪽, z = 위. 바닥 = z = -ARM_BASE_HEIGHT
손목 카메라 방향 (2026-11-30 사진 확인): 그리퍼와 같은 쪽을 보고, 화면은 90° 돌려서 씀
"""

import json
import math

import numpy as np

import config
from soarm.kinematics import frames

NEAR_VIEW_PITCH = -65.0  # 근접 모드에서 카메라가 보는 아래 각도 (도). -65 = 앞 10~39cm 바닥이 보임 (팔이 닿는 12~33cm 포함)
NEAR_LOOK_DIST = 0.22  # 화면 한가운데가 팔 받침 앞 이 거리(m)의 바닥을 보게
MIN_CLEAR_CM = 3.0  # 팔 어느 부분도 받침 바닥보다 이만큼 위 (차체에 안 닿게)

# 그리퍼 좌표축 → 카메라 좌표축 (돌린 화면 기준: 오른쪽 = x, 아래 = y, 보는 방향 = z)
# 기본 자세에서 그리퍼 x 축 = 아래, y 축 = 왼쪽, z 축 = 앞 (설계도 계산) 이고
# 돌린 화면의 오른쪽 = 오른쪽(-y), 아래 = 아래(+x), 보는 방향 = 앞(+z)
_CAM_IN_GRIP = np.array(
    [[0, 1, 0], [-1, 0, 0], [0, 0, 1]], float
)  # 열 = 카메라 x · y · z 축을 그리퍼 축으로 쓴 것


class WristCam:
    def __init__(self, intrinsics_file=config.WRIST_CAM_INTRINSICS):
        w, h = config.CAMERA_SIZE
        if abs(config.CAMERA_ROTATE) == 90:
            w, h = h, w  # 돌린 화면 (480 × 640)
        self.size = (w, h)
        self.dist = None
        self.calibrated = intrinsics_file.exists()
        if self.calibrated:  # 체스판으로 잰 렌즈 값
            d = json.loads(intrinsics_file.read_text(encoding="utf-8"))
            self.K = np.array(d["K"], float)
            self.dist = np.array(d["dist"], float)
            self.size = tuple(d["size"])
        else:  # 대략값 (시야각으로 짐작)
            f = (w / 2) / math.tan(math.radians(config.WRIST_CAM_HFOV_DEG / 2))
            self.K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], float)

    def pose(self, q_deg):
        """관절 각도(도, 5개) → 카메라 위치 (m) 와 방향 (3×3, 열 = 카메라 x · y · z 축)"""
        T = frames(q_deg)[-1][1]  # 그리퍼 끝
        R_g = T[:3, :3]
        offset_g = np.array([-config.WRIST_CAM_UP, config.WRIST_CAM_LEFT, -config.WRIST_CAM_BACK])
        return T[:3, 3] + R_g @ offset_g, R_g @ _CAM_IN_GRIP

    def pixel_to_floor(self, u, v, q_deg, floor_z=None):
        """화면 (u, v) 픽셀 → 팔 기준 바닥 (x, y) m. 시선이 바닥에 안 닿으면 None"""
        floor_z = -config.ARM_BASE_HEIGHT if floor_z is None else floor_z
        if self.dist is not None:  # 렌즈 휘어짐 펴기
            import cv2

            p = cv2.undistortPoints(np.array([[[u, v]]], np.float64), self.K, self.dist)[0, 0]
            ray_c = np.array([p[0], p[1], 1.0])
        else:
            ray_c = np.linalg.solve(self.K, np.array([u, v, 1.0]))
        pos, R = self.pose(q_deg)
        ray = R @ ray_c
        if ray[2] > -1e-6:  # 위나 수평을 봄 → 바닥에 안 닿음
            return None
        t = (floor_z - pos[2]) / ray[2]
        hit = pos + t * ray
        return float(hit[0]), float(hit[1])

    def footprint(self, q_deg):
        """화면 네 모서리 · 가운데가 바닥 어디에 닿나 (cm) — 근접 모드에서 보이는 구역"""
        w, h = self.size
        pts = {
            "가운데": (w / 2, h / 2),
            "왼쪽 위": (0, 0),
            "오른쪽 위": (w, 0),
            "왼쪽 아래": (0, h),
            "오른쪽 아래": (w, h),
        }
        out = {}
        for k, (u, v) in pts.items():
            p = self.pixel_to_floor(u, v, q_deg)
            out[k] = None if p is None else (round(p[0] * 100, 1), round(p[1] * 100, 1))
        return out

    def masked(self, det):
        """그리퍼 손가락이 가리는 화면 오른쪽 구역의 인식은 버림"""
        u = (det["box"][0] + det["box"][2]) / 2
        return u > self.size[0] * (1 - config.WRIST_CAM_MASK_RIGHT)


def _view_pitch(q):
    a = frames(q)[-1][1][:3, 2]  # 그리퍼(= 카메라)가 보는 방향
    return math.degrees(math.atan2(a[2], math.hypot(a[0], a[1])))


def _lowest_cm(q):
    return min(f[1][2, 3] for f in frames(q)[3:]) * 100


def near_pose_deg(pitch=NEAR_VIEW_PITCH, look_dist=NEAR_LOOK_DIST):
    """바닥 보기 자세 (설계도 각도, 도). 조건을 만족하는 자세 중 카메라가 가장 높은 것
    조건: 카메라가 pitch 로 아래를 봄 · 화면 가운데가 앞 look_dist 바닥 · 팔이 차체에 안 닿음"""
    from arm_ik import TICKS_PER_DEG
    from soarm.driver_sdk import JOINT_LIMITS as lim

    deg = lambda raw: (raw - 2048) / TICKS_PER_DEG  # noqa: E731
    rng = {s: (deg(lim[s]["min"] + 60), deg(lim[s]["max"] - 60)) for s in (2, 3, 4)}
    cam = WristCam()
    floor_z = -config.ARM_BASE_HEIGHT
    best = None
    for sh in np.arange(rng[2][0], rng[2][1], 4.0):
        for el in np.arange(rng[3][0], rng[3][1], 4.0):
            w = 0.0
            for _ in range(3):  # 손목으로 보는 각도 맞추기 (손목 + = 아래로, 1:1)
                w += _view_pitch([0, sh, el, w, 0]) - pitch
            if not rng[4][0] <= w <= rng[4][1]:
                continue
            q = [0, sh, el, w, 0]
            if abs(_view_pitch(q) - pitch) > 1.0 or _lowest_cm(q) < MIN_CLEAR_CM:
                continue
            pos, R = cam.pose(q)
            if pos[2] - floor_z < 0.10:  # 카메라가 바닥에서 10cm 는 넘게
                continue
            ray = R[:, 2]
            if ray[0] <= 0.2:  # 반드시 앞쪽을 볼 것 (뒤 · 옆을 보는 자세 제외)
                continue
            hit_x = pos[0] + (floor_z - pos[2]) / ray[2] * ray[0]
            cost = abs(hit_x - look_dist) * 10 - pos[2]  # 목표 거리 우선, 그다음 높을수록 좋음
            if best is None or cost < best[0]:
                best = (cost, q, pos, hit_x)
    if best is None:
        return None
    q = np.array(best[1], float)

    # 카메라가 그리퍼 옆에 붙어 있어 보이는 구역이 옆으로 치우침 → 베이스를 돌려 화면 가운데가 정면(y=0)을 보게
    # (방향을 짐작하지 않고 -30° ~ +30° 를 0.5° 씩 대 보며 가장 정면에 가까운 각도를 고름)
    def center_y(base):
        qq = q.copy()
        qq[0] = base
        pos, R = cam.pose(qq)
        ray = R[:, 2]
        return abs(pos[1] + (floor_z - pos[2]) / ray[2] * ray[1])

    q[0] = min(np.arange(-30.0, 30.5, 0.5), key=center_y)
    return q


def near_pose_goals(**kw):
    """바닥 보기 자세의 서보 목표 {1..5}. 못 찾으면 None"""
    from arm_ik import urdf_deg_to_raw

    q = near_pose_deg(**kw)
    if q is None:
        return None
    return {sid: urdf_deg_to_raw(sid, q[sid - 1]) for sid in range(1, 6)}
