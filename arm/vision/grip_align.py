"""그리퍼(손목) 카메라로 '집기 직전' 위치 맞추기.

차량 깊이 카메라는 차 바로 앞(약 30cm 안)에서 거리를 못 잰다. 그런데 팔이 집는 곳이 바로 그 구역.
그래서 팔을 물체 위(ABOVE)에 먼저 보낸 뒤, 손목 카메라로 '물체가 집게 정중앙 아래에 있나' 를 보고 고친다.

    aligner = GripAligner(look=lambda: 손목카메라_인식결과)
    dx, dy = aligner.step(["cup"], base_angle)    # 팔을 이만큼(m) 옮기면 정중앙에 가까워짐. 못 보면 None

준비물 (16_grip_cam_calib.py 가 한 번 만들어 둠, data/grip_cam.json):
  target_px : 물체가 집게 '정중앙 아래' 에 있을 때 화면 속 위치 (픽셀)
  J         : 팔을 앞(x)·왼쪽(y)으로 1m 옮기면 화면 속 물체가 몇 픽셀 움직이나 (2×2 표)
              → 카메라가 누워 있든 뒤집혀 있든 이 표 하나로 다 맞춰진다
"""

import json
import math

import numpy as np

import config

CALIB_FILE = config.DATA_DIR / "grip_cam.json"


def calib_file(name):
    """물건마다 보정 파일 따로 (보이는 자리가 물체 높이에 따라 달라서).
    주황 막대 등 색('color') · 'any' 는 예전처럼 grip_cam.json, 우리 물건은 grip_cam_<이름>.json (예: grip_cam_remote.json)"""
    return CALIB_FILE if name in ("color", "any") else config.DATA_DIR / f"grip_cam_{name}.json"


DONE_PX = 6  # 목표와 이 픽셀 안이면 '맞음'
MAX_STEP = 0.03  # 한 번에 최대 3cm 만 고침 (잘못 본 경우 크게 엇나가지 않게)
GAIN = 0.8  # 계산한 양의 80% 만 움직임 (넘치지 않고 천천히 다가감)


class GripAligner:
    def __init__(self, look, calib=None, log=print):
        self.look = look  # () → 손목 카메라 인식 결과 목록 (가장 최근 사진)
        self.log = log
        if calib is None and CALIB_FILE.exists():
            calib = json.loads(CALIB_FILE.read_text(encoding="utf-8"))
        self.calib = calib

    @property
    def ready(self):
        return bool(self.calib)

    def find(self, names):
        """손목 카메라에 보이는 목표 물체 중 가장 큰 것 (가장 가까움) → 화면 속 가운데 (u, v) 픽셀"""
        hits = [d for d in self.look() if d["name"] in names]
        if not hits:
            return None
        d = max(hits, key=lambda d: d.get("area", 0))
        x1, y1, x2, y2 = d["box"]
        return (x1 + x2) / 2, (y1 + y2) / 2

    def step(self, names, base_angle=0.0):
        """한 번 보고 → 팔을 얼마나 옮길지 (dx, dy) m, 팔 받침 기준.
        반환: (0, 0) = 이미 맞음 / None = 물체가 안 보임"""
        p = self.find(names)
        if p is None:
            return None
        err = np.array(self.calib["target_px"], float) - np.array(p, float)  # 목표까지 남은 픽셀
        if np.hypot(*err) <= DONE_PX:
            return 0.0, 0.0
        J = np.array(self.calib["J"], float)
        d_local = np.linalg.solve(J, err)  # 보정할 때(베이스 정면) 기준으로 몇 m 옮길지
        # 베이스가 돌아가 있으면 카메라도 같이 돌아가 있음 → 그만큼 되돌려서 팔 받침 기준으로
        c, s = math.cos(base_angle), math.sin(base_angle)
        d = np.array([c * d_local[0] - s * d_local[1], s * d_local[0] + c * d_local[1]]) * GAIN
        n = float(np.hypot(*d))
        if n > MAX_STEP:
            d *= MAX_STEP / n
        return float(d[0]), float(d[1])


def solve_calibration(p_center, p_xplus, p_xminus, p_yplus, p_yminus, delta):
    """보정 계산: 정중앙 사진 1장 + 앞뒤 · 좌우로 delta(m) 옮긴 사진 4장의 물체 위치(픽셀) → 보정값.
    팔이 +x 로 가면 물체는 화면에서 반대로 움직인다 → J 는 '팔 이동 → 물체 픽셀 이동'"""
    jx = (np.array(p_xplus) - np.array(p_xminus)) / (2 * delta)  # 앞으로 1m 당 픽셀 변화
    jy = (np.array(p_yplus) - np.array(p_yminus)) / (2 * delta)  # 왼쪽으로 1m 당 픽셀 변화
    J = np.column_stack([jx, jy])
    if abs(np.linalg.det(J)) < 1e-3 * np.linalg.norm(J) ** 2:  # 두 방향이 거의 같음 = 잘못 잰 것
        raise ValueError(
            "앞뒤 · 좌우 움직임이 화면에서 구분되지 않습니다 (물체가 흔들렸거나 잘못 인식)"
        )
    return {"target_px": [float(p_center[0]), float(p_center[1])], "J": J.tolist(), "delta": delta}
