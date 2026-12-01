"""인식 결과(화면 속 상자) → 차 기준 위치 (m). 임무는 '화면 픽셀' 이 아니라 이 위치로 판단한다.

    Locator()             가상 세계(시험)용: 인식 결과에 들어 있는 정답 위치(sim_xy)를 그대로 씀
    DepthLocator(cam)     실물용: 차량 깊이 카메라(HP60C)가 '잰 거리' 로 위치 계산

카메라 역할 (2026-11-30 정리, C270 고정 카메라는 쓰지 않기로 함):
  차량 깊이 카메라 = 찾기 · 거리 · 사람 감시 / 손목 카메라 = 집기 직전 위치 맞춤 (vision/grip_align.py)

좌표: 차 기준 x = 앞, y = 왼쪽 (m) / 팔 기준 = 차 기준에서 ARM_OFFSET_X 를 뺀 것
"""

import math

import config


class Locator:
    """기본(가상 세계용). 정답 위치가 없는 인식 결과는 '모름'(None)"""

    def bearing(self, det):
        """방향 (rad, + = 왼쪽)"""
        x, y = det["sim_xy"]
        return math.atan2(y, x)

    def car_xy(self, det):
        """차 기준 위치 (x, y) m. 모르면 None"""
        return det.get("sim_xy")

    def arm_xyz(self, det):
        """집기용: 팔 기준 (x, y, z) m. 물체는 바닥 위 GRASP_HEIGHT 높이를 잡는다"""
        p = self.car_xy(det)
        if p is None:
            return None
        return (p[0] - config.ARM_OFFSET_X, p[1], -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT)


class DepthLocator(Locator):
    """차량 깊이 카메라(HP60C)용: 상자 가운데의 '잰 거리' 로 위치를 바로 계산.
    거리를 못 재면(너무 가까움 · 반사) 사람은 화면 속 키로 짐작, 물체는 None (= 손목 카메라 · 차 이동에 맡김)"""

    def __init__(self, camera):
        self.camera = camera  # vision.depth_camera.Ros2DepthCamera

    def bearing(self, det):
        if "sim_xy" in det:
            return super().bearing(det)
        fx, _, cx, _ = self.camera.K
        u = (det["box"][0] + det["box"][2]) / 2
        return math.atan2(cx - u, fx)

    def car_xy(self, det):
        if "sim_xy" in det:
            return det["sim_xy"]
        from vision.depth_camera import box_depth_m, pixel_to_car

        depth, _ = self.camera.latest_depth()
        d = None if depth is None else box_depth_m(depth, det["box"])
        if d is not None:
            x1, y1, x2, y2 = det["box"]
            x, y, _ = pixel_to_car((x1 + x2) / 2, (y1 + y2) / 2, d, self.camera.K)
            return x, y
        if det["name"] == "person":  # 거리를 못 잼 → 화면 속 키로 짐작
            fy = self.camera.K[1]
            dist = fy * config.PERSON_HEIGHT / max(1, det["box"][3] - det["box"][1])
            b = self.bearing(det)
            return dist * math.cos(b), dist * math.sin(b)
        return None
