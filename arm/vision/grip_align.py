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
import os
import time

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
VOTE_FRAMES = 5  # 새 사진 이만큼 보고
VOTE_NEED = 3  # 그중 이만큼 이상에서 같은 자리에 보여야 '찾음' (순간 착각 거르기)
VOTE_RADIUS_PX = 40  # '같은 자리' = 가운데가 이 픽셀 안 (팔은 멈춘 상태라 물체가 거의 안 움직임)
FRAME_GAP = 0.08  # 사진 사이 기다림(초). 손목 카메라 약 15장/초


class GripAligner:
    def __init__(self, look, calib=None, log=print, frame_gap=FRAME_GAP, frame_id=None):
        self.look = look  # () → 손목 카메라 인식 결과 목록 (가장 최근 사진)
        self.log = log
        self.frame_gap = frame_gap  # 가상 세계 시험은 0 (기다릴 필요 없음)
        self.frame_id = frame_id  # () → 방금 look 이 본 사진의 번호 · 찍은 시각 (있으면 같은 사진을 두 번 안 셈)
        if calib is None and CALIB_FILE.exists():
            calib = json.loads(CALIB_FILE.read_text(encoding="utf-8"))
        self.calib = calib
        self.last_measurement = None
        self.last_vote_points = ()

    @property
    def ready(self):
        return bool(self.calib)

    def find(self, names):
        """손목 카메라로 '여러 장' 보고 목표 물체의 화면 속 가운데 (u, v) 픽셀. 확실하지 않으면 None.

        사진 한 장만 믿으면, 한 번 잘못 본 것(의자를 휴대폰으로 등)에 팔이 그대로 따라간다.
        그래서 새 사진 VOTE_FRAMES(5)장을 보고, 같은 물체가 '거의 같은 자리' 에 VOTE_NEED(3)장 이상
        나와야 인정한다. 위치는 그 사진들의 가운데 값(중앙값)을 써서 튀는 값을 무시한다.
        못 찾은 사진도 5장에 포함된다 (5장 중 2장만 보이면 '안 보임')."""
        samples = self._fresh_samples(names)
        best = None  # (표 수, 넓이, 모인 가운데들)
        for i, sample in enumerate(samples):
            for d in sample:  # 후보 하나마다: 다른 사진에도 같은 자리에 있나
                group = [self._center(d)]
                for j, other in enumerate(samples):
                    if j == i:
                        continue
                    near = [
                        o
                        for o in other
                        if o["name"] == d["name"]
                        and math.dist(self._center(o), group[0]) <= VOTE_RADIUS_PX
                    ]
                    if near:  # 그 사진에서 가장 가까운 것 하나만 한 표
                        group.append(
                            min(
                                (self._center(o) for o in near),
                                key=lambda c: math.dist(c, group[0]),
                            )
                        )
                key = (len(group), d.get("area", 0))  # 표가 같으면 큰 것(가까운 것)
                if best is None or key > best[:2]:
                    best = (len(group), d.get("area", 0), group)
        self.last_vote_points = tuple(best[2]) if best is not None else ()
        if best is None or best[0] < VOTE_NEED:
            if best is not None:
                self.log(
                    f"  손목 카메라: {VOTE_FRAMES}장 중 {best[0]}장만 보임 → 확실하지 않아 '안 보임' 으로 봄"
                )
            return None
        pts = np.array(best[2], float)
        return float(np.median(pts[:, 0])), float(np.median(pts[:, 1]))

    @property
    def ref(self):
        """화면 속 기준점: "mass" = 물체 무게 중심 / "end" = 안 잘린 쪽 끝 (화면보다 긴 물체, 2026-12-07 리모컨).
        보정 파일에 적힌 것을 따름 (보정과 집기가 같은 기준이어야 함). 없으면 MOBILE_ARM_GRIP_REF (기본 mass)"""
        return (self.calib or {}).get("ref") or os.environ.get("MOBILE_ARM_GRIP_REF", "mass")

    def _center(self, d):
        if (
            self.ref == "vcenter"
        ):  # 긴 물체: 보이는 끝 + 길이 절반 = 화면 밖일 수도 있는 진짜 가운데
            c = virtual_center(d, self.calib)
            if c is not None:
                return c
        if (
            self.ref in ("end", "vcenter") and d.get("end_px") is not None
        ):  # 긴 물체: 안 잘린 쪽 끝 (vision/orient.py)
            return tuple(d["end_px"])
        if (
            d.get("mass_px") is not None
        ):  # 물체 모양의 무게 중심을 재 두었으면 그것 (vision/orient.py)
            return tuple(d["mass_px"])
        x1, y1, x2, y2 = d["box"]
        return (x1 + x2) / 2, (y1 + y2) / 2

    def _fresh_samples(self, names):
        """서로 다른 새 사진 VOTE_FRAMES 장의 결과 (목표 물체만).
        frame_id 가 있으면 사진 번호로 같은 사진을 걸러 냄 (같은 번호 = 한 표).
        없으면 사진 사이에 frame_gap 만큼 기다려 새 사진이 오게 함 (상자 내용으로 구분하면,
        멈춘 팔에서 다른 사진인데도 상자가 똑같아 표가 사라질 수 있어서 내용으로는 구분하지 않음)"""
        samples, last = [], object()
        for _ in range(VOTE_FRAMES * 3):  # 카메라가 멈춰도 무한히 기다리지 않게
            found = self.look()
            fid = self.frame_id() if self.frame_id else object()  # 번호가 없으면 늘 '새 사진'
            if (
                fid is not None and fid != last
            ):  # None = 오래된 사진이라 못 봄 (카메라 끊김) → 표로 안 셈
                samples.append([d for d in found if d["name"] in names])
                last = fid
                if len(samples) >= VOTE_FRAMES:
                    break
            if self.frame_gap:
                time.sleep(self.frame_gap)  # 카메라가 다음 사진을 찍을 시간
        return samples

    def angle(self, names):
        """여러 장 보고 목표 물체의 '긴 축' 각도 → (각도 °, 길쭉함). 확실하지 않으면 None.
        사진마다 집게 정중앙 자리(target_px)에 가장 가까운 물체 하나의 각도를 모으고,
        VOTE_NEED 장 이상에서 재져야 인정 (각도는 vision/orient.py 가 hits 에 붙여 둔 "angle")"""
        from vision.orient import mean_axis

        tp = self.calib.get("target_px") if self.calib else None
        angs, elongs = [], []
        for sample in self._fresh_samples(names):
            hits = [d for d in sample if d.get("angle") is not None]
            if not hits:
                continue
            d = (
                min(hits, key=lambda d: math.dist(self._center(d), tp))
                if tp
                else max(hits, key=lambda d: d.get("area", 0))
            )
            angs.append(d["angle"])
            elongs.append(d.get("elong") or 1.0)
        if len(angs) < VOTE_NEED:
            return None
        return mean_axis(angs), float(np.median(elongs))

    def step(self, names, base_angle=0.0, img_rot_deg=0.0):
        """여러 장 보고(find) → 팔을 얼마나 옮길지 (dx, dy) m, 팔 받침 기준.
        img_rot_deg: 손목을 돌려 카메라 화면이 돌아간 각도 (= roll_k × 손목 각도). 0 = 보정 때와 같음
        반환: (0, 0) = 이미 맞음 / None = 물체가 안 보임"""
        p = self.find(names)
        self.last_measurement = {
            "reference": self.ref,
            "target_px": (self.calib or {}).get("target_px"),
            "detected_px": p,
            "vote_points_px": self.last_vote_points,
            "image_rotation_deg": img_rot_deg,
        }
        if p is None:
            return None
        err = np.array(self.calib["target_px"], float) - np.array(p, float)  # 목표까지 남은 픽셀
        if np.hypot(*err) <= DONE_PX:
            return 0.0, 0.0
        J = np.array(self.calib["J"], float)
        if img_rot_deg:  # 카메라가 손목과 같이 돌았으면 표도 같이 돌림
            from vision.orient import rotate_J

            J = rotate_J(J, img_rot_deg)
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
    if (
        np.linalg.norm(J) < 1 or abs(np.linalg.det(J)) < 1e-3 * np.linalg.norm(J) ** 2
    ):  # 화면에서 안 움직임 · 두 방향이 같음 = 잘못 잰 것
        raise ValueError(
            "앞뒤 · 좌우 움직임이 화면에서 구분되지 않습니다 (물체가 흔들렸거나 잘못 인식)"
        )
    return {"target_px": [float(p_center[0]), float(p_center[1])], "J": J.tolist(), "delta": delta}


def virtual_center(d, calib):
    """화면보다 긴 물체(리모컨)의 '진짜 가운데' 픽셀 = 안 잘린 끝 + 긴 축을 따라 (길이 ÷ 2).
    길이(m)는 보정 파일 object_len_m, 픽셀로는 J(팔 1m 이동 → 몇 픽셀)로 바꿈. 못 구하면 None.
    2026-12-07: '끝' 을 기준으로 하면 물체 각도가 보정 때와 조금만 달라도(끝이 가운데서 10cm) 몇 cm 씩
    틀어짐 → 각도와 상관없는 '가운데' 를 계산해서 씀 (손가락 사이에 오는 곳 = 가운데)"""
    L = (calib or {}).get("object_len_m")
    half_px = (calib or {}).get("half_len_px")  # 길이 절반을 픽셀로 직접 잰 값 (있으면 이것)
    E, ang, M = d.get("end_px"), d.get("angle"), d.get("mass_px")
    if not (half_px or (L and calib.get("J"))) or E is None or ang is None or M is None:
        return None
    t = math.radians(ang)
    a = np.array([math.cos(t), -math.sin(t)])  # 긴 축 방향 (화면 y 는 아래가 +)
    if np.dot(np.array(M) - np.array(E), a) < 0:  # 끝에서 몸통 쪽으로
        a = -a
    if half_px:
        # 2026-12-07: J 로 바꾸면 방향마다 203~334 픽셀로 들쭉날쭉 (J 가 팔 움직임 오차를 품음) →
        # 세 각도 보정에서 '가운데가 같은 자리' 가 되도록 직접 맞춘 값(238)을 씀
        D = float(half_px)
    else:
        w = np.linalg.solve(
            np.array(calib["J"], float), a
        )  # 화면 1픽셀 = 바닥에서 몇 m (이 방향으로)
        D = (L / 2) / float(np.linalg.norm(w))  # 길이 절반 = 몇 픽셀
    return float(E[0] + D * a[0]), float(E[1] + D * a[1])
