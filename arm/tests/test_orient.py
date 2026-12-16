"""물체 방향 재기(vision/orient.py) · 손목 방향 맞춤(arm_skills.align_roll) 시험 — 팔 · 카메라 없이.

.venv\\Scripts\\python.exe -m pytest tests/test_orient.py -q
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision.color_find import find_color

import arm_skills
from vision.orient import add_angles, mean_axis, roll_target, rotate_J, wrap90


def picture(angle, color=(0, 128, 255), size=(140, 40), round_=False):
    """어두운 바닥 위에 '화면에서 반시계로 angle° 돈' 막대(또는 동그라미) 하나를 그린 가짜 사진"""
    img = np.full((480, 640, 3), 40, np.uint8)
    if round_:
        cv2.circle(img, (320, 240), 50, color, -1)
    else:
        # OpenCV 의 각도는 화면 y 아래 기준(시계 방향 +) → 우리 기준(반시계 +)과 반대라 - 를 붙임
        pts = cv2.boxPoints(((320, 240), size, -angle)).astype(np.int32)
        cv2.fillPoly(img, [pts], color)
    return img


def axis_diff(a, b):
    return abs(wrap90(a - b))


@pytest.mark.parametrize("angle", [0, 30, 60, 89, -45, -80])
def test_color_blob_angle(angle):
    """주황 막대: 색 덩어리로 잰 각도가 그린 각도와 3° 안"""
    hits = find_color(picture(angle), "orange")
    assert hits and axis_diff(hits[0]["angle"], angle) < 3
    assert hits[0]["elong"] > 2


@pytest.mark.parametrize("angle", [0, 30, -60])
def test_box_edge_angle(angle):
    """AI 상자만 있을 때(색 없음, 회색 막대 = 투명 물체 흉내): 상자 안 윤곽선으로 잰 각도가 5° 안"""
    img = picture(angle, color=(90, 90, 90))
    hits = add_angles(img, [{"name": "remote", "box": (220, 140, 420, 340)}])
    assert hits[0]["angle"] is not None and axis_diff(hits[0]["angle"], angle) < 5


def test_round_object_has_no_direction():
    """동그란 물체(컵 윗면)는 길쭉함이 1 근처 → 손목을 돌리지 않음"""
    hits = find_color(picture(0, round_=True), "orange")
    assert hits[0]["elong"] < 1.2
    edge = add_angles(
        picture(0, color=(90, 90, 90), round_=True), [{"name": "cup", "box": (250, 170, 390, 310)}]
    )
    assert edge[0]["elong"] < 1.4


def test_mean_axis_wraps():
    """89° 와 -89° 의 평균은 0° 가 아니라 90° 근처 (같은 방향이므로)"""
    assert axis_diff(mean_axis([89, -89, 88]), 90) < 2


def test_rotate_J():
    """화면이 반시계 90° 돌면 오른쪽(+u) 움직임은 위쪽(-v) 움직임이 됨"""
    J = rotate_J(np.eye(2), 90)
    assert np.allclose(J @ [1, 0], [0, -1], atol=1e-9)


@pytest.mark.parametrize("k", [1.0, -1.0])
@pytest.mark.parametrize("obj", [0, 40, -70, 85])
def test_roll_target_one_step(k, obj):
    """카메라가 집게에 붙어 있으면(roll_k=±1) 한 번 계산으로 바로 맞는 각도가 나옴"""
    calib = {"good_axis_deg": 10.0, "roll_k": k}

    def seen(roll):
        return wrap90(obj + k * roll)

    target, err = roll_target(seen(0), 0.0, calib)
    assert -90 <= target <= 90
    assert axis_diff(seen(target), 10.0) < 1e-6


class FakeAligner:
    """가짜 손목 카메라: 손목 각도에 따라 화면 속 물체 각도가 바뀜"""

    def __init__(self, skills, obj, k=-1.0, elong=3.0):
        self.skills, self.obj, self.k, self.elong = skills, obj, k, elong
        self.calib = {
            "target_px": [320, 240],
            "J": [[1, 0], [0, 1]],
            "good_axis_deg": 0.0,
            "roll_k": k,
        }

    def angle(self, names):
        return wrap90(self.obj + self.k * self.skills.roll_deg), self.elong


def make_skills(monkeypatch, obj, elong=3.0):
    monkeypatch.setattr(arm_skills, "ALIGN_SETTLE", 0)
    skills = arm_skills.ArmSkills(bot=None, log=lambda *_: None)
    skills.reach = lambda xyz, *a, roll=None, **kw: setattr(
        skills, "roll_deg", roll if roll is not None else skills.roll_deg
    )
    skills.aligner = FakeAligner(skills, obj, elong=elong)
    return skills


@pytest.mark.parametrize("obj", [0, 25, 60, -80])
def test_align_roll_converges(monkeypatch, obj):
    """리모컨이 obj° 돌아가 있으면 손목이 돌아서 화면 속 방향이 '잘 집는 방향(0°)' 이 됨"""
    skills = make_skills(monkeypatch, obj)
    roll = skills.align_roll(0.24, 0, 0, ["remote"])
    assert roll is not None and -90 <= roll <= 90
    assert axis_diff(skills.aligner.angle(None)[0], 0.0) < 6


def test_align_roll_skips_round(monkeypatch):
    """컵처럼 동그라면 손목을 돌리지 않음 (None, 손목 0° 그대로)"""
    skills = make_skills(monkeypatch, 40, elong=1.1)
    assert skills.align_roll(0.24, 0, 0, ["cup"]) is None
    assert skills.roll_deg == 0.0


def test_align_roll_without_calib(monkeypatch):
    """손목 회전 보정(41)을 안 했으면 건너뜀 — 예전처럼 집기는 계속"""
    skills = make_skills(monkeypatch, 40)
    skills.aligner.calib = {"target_px": [320, 240], "J": [[1, 0], [0, 1]]}
    assert skills.align_roll(0.24, 0, 0, ["remote"]) is None


def test_blob_center_uses_whole_object_not_box():
    """AI 상자가 리모컨 위쪽 절반만 덮어도, 무게 중심은 리모컨 전체의 가운데 (2026-12-07 끝을 잡던 문제)"""
    import numpy as np

    from vision.orient import blob_center

    img = np.full((640, 480, 3), 170, np.uint8)  # 밝은 바닥
    img[200:440, 210:270] = 30  # 어두운 리모컨 (가운데 = 240, 320)
    (u, v), cut, _ = blob_center(img, (205, 200, 275, 330))  # 상자는 위쪽 절반쯤만
    assert abs(u - 239.5) < 3 and abs(v - 319.5) < 3
    assert cut is False


def test_blob_center_marks_cut_object():
    import numpy as np

    from vision.orient import blob_center

    img = np.full((640, 480, 3), 170, np.uint8)
    img[0:200, 210:270] = 30  # 화면 위쪽 밖으로 잘린 물체
    _, cut, _ = blob_center(img, (205, 0, 275, 200))
    assert cut is True


def test_mass_center_does_not_clash_with_detector_center():
    """AI 결과의 'center' (화면 비율 0~1) 를 픽셀로 착각하면 안 됨 (2026-12-07 보정이 (0,0) 으로 나온 버그)"""
    import numpy as np

    from vision.grip_align import GripAligner
    from vision.orient import add_angles

    img = np.full((640, 480, 3), 170, np.uint8)
    img[200:440, 210:270] = 30
    hits = add_angles(img, [{"name": "remote", "box": (205, 200, 275, 330), "center": (0.5, 0.4)}])
    u, v = GripAligner(lambda: [], calib={"ref": "mass"})._center(hits[0])
    assert abs(u - 239.5) < 3 and abs(v - 319.5) < 3


def test_visible_end_of_cut_long_object():
    """화면보다 긴 물체(왼쪽이 잘림) → 오른쪽 안 잘린 끝을 기준점으로"""
    import numpy as np

    from vision.grip_align import GripAligner
    from vision.orient import add_angles

    img = np.full((640, 480, 3), 170, np.uint8)
    img[280:340, 0:400] = 30  # 왼쪽 화면 밖으로 이어지는 긴 물체, 오른쪽 끝 u=399
    hits = add_angles(img, [{"name": "remote", "box": (0, 270, 410, 350)}])
    assert hits[0]["cut"] is True
    u, v = GripAligner(lambda: [], calib={"ref": "end"})._center(hits[0])
    assert abs(u - 396) < 6 and abs(v - 309.5) < 4  # 끝 3% 점들의 평균이라 끝에서 조금 안쪽


def test_calib_at_roll_interpolates_between_measured_rolls():
    from vision.orient import calib_at_roll

    c = {
        "target_px": [100, 200],
        "J": [[1, 0], [0, 1]],
        "good_axis_deg": 20.0,
        "by_roll": {"-40": {"target_px": [140, 160], "J": [[3, 0], [0, 3]], "good_axis_deg": 60.0}},
    }
    assert calib_at_roll({"target_px": [0, 0]}, 10) is None  # 각도별 보정 없음
    m = calib_at_roll(c, -20)  # 0° 와 -40° 의 가운데
    assert (
        m["target_px"] == [120, 180]
        and m["J"] == [[2, 0], [0, 2]]
        and abs(m["good_axis_deg"] - 40) < 1e-6
    )
    assert calib_at_roll(c, -70)["target_px"] == [140, 160]  # 잰 범위 밖 = 끝 값
    assert calib_at_roll(c, 30)["target_px"] == [100, 200]


def test_virtual_center_is_end_plus_half_length_toward_body():
    """보이는 끝에서 몸통 쪽으로 길이 절반 (J 가 1m=1000픽셀이면 20cm 물체 → 100픽셀)"""
    from vision.grip_align import virtual_center

    calib = {"object_len_m": 0.2, "J": [[1000, 0], [0, 1000]]}
    u, v = virtual_center({"end_px": (400, 300), "angle": 0.0, "mass_px": (300, 300)}, calib)
    assert abs(u - 300) < 1e-6 and abs(v - 300) < 1e-6
    assert (
        virtual_center({"end_px": (400, 300), "angle": None, "mass_px": (300, 300)}, calib) is None
    )
