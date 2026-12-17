"""fall_view 테스트: 관절·뼈대 고르기, 자세 글자, 그림 (가짜 관절 좌표와 검은 사진)."""

import numpy as np
import pytest

from car.fall_judge import FallJudgeConfig, PoseObservation, Posture, PostureReading
from car.fall_view import (
    BONE_COLOR,
    JOINT_COLOR,
    POSTURE_COLORS,
    SKELETON,
    draw_fall_view,
    encode_fall_view_jpeg,
    posture_label,
    skeleton_segments,
    visible_joints,
)

H, W = 480, 640


def lying_keypoints(conf: float = 0.9) -> np.ndarray:
    """화면 가로로 누운 사람: 머리 왼쪽(x 120), 발 오른쪽(x 520), 높이 y 300 근처."""
    kp = np.zeros((17, 3))
    xs = [120, 115, 115, 110, 110, 180, 180, 240, 240, 290, 290, 340, 340, 430, 430, 520, 520]
    for i, x in enumerate(xs):
        y = 290 if i % 2 else 310  # 왼쪽(홀수)·오른쪽(짝수) 관절을 위아래로 조금 떨어뜨림
        kp[i] = (x, y, conf)
    return kp


def person(kp, box=(100, 270, 540, 330), score=0.7):
    return PoseObservation(score, box, kp, 0.0)


def color_pixels(img, bgr):
    return int(np.all(img == np.array(bgr, np.uint8), axis=2).sum())


def test_visible_joints_skips_low_confidence_and_bad_shapes():
    kp = lying_keypoints()
    kp[0, 2] = 0.2  # 코는 확신이 낮다
    joints = visible_joints(kp, 0.5)
    assert len(joints) == 16
    assert all(i != 0 for i, _, _ in joints)
    assert visible_joints(None, 0.5) == []
    assert visible_joints(np.zeros((5, 3)), 0.5) == []  # 모양이 틀리면 그리지 않는다


def test_skeleton_needs_both_ends():
    kp = lying_keypoints()
    assert len(skeleton_segments(kp, 0.5)) == len(SKELETON)
    kp[7, 2] = 0.0  # 왼 팔꿈치가 안 보이면 어깨-팔꿈치, 팔꿈치-손목 두 선이 빠진다
    assert len(skeleton_segments(kp, 0.5)) == len(SKELETON) - 2


def test_posture_label_texts():
    assert posture_label(PostureReading(Posture.LYING, "tilt", 78.4)) == "lying tilt 78"
    assert posture_label(PostureReading(Posture.UPRIGHT, "box", 0.63)) == "upright box 0.6"
    assert posture_label(PostureReading(Posture.UNKNOWN, "none", None)) == "unknown"


def test_draws_lying_person_red_with_joints_and_keeps_original():
    pytest.importorskip("cv2")  # CI 3.10에는 OpenCV가 없다. 차 컨테이너·PC에서 돈다
    src = np.zeros((H, W, 3), np.uint8)
    out = draw_fall_view(src, [person(lying_keypoints())], "check | confirmed")

    assert not src.any()  # 원본은 그대로
    assert out.shape == src.shape
    assert color_pixels(out, POSTURE_COLORS[Posture.LYING]) > 0  # 누움은 빨간 네모
    assert color_pixels(out, POSTURE_COLORS[Posture.UPRIGHT]) == 0
    assert color_pixels(out, JOINT_COLOR) > 0  # 관절 점
    assert color_pixels(out, BONE_COLOR) > 0  # 뼈대 선


def test_person_without_keypoints_gets_box_only():
    pytest.importorskip("cv2")
    src = np.zeros((H, W, 3), np.uint8)
    standing = PoseObservation(0.9, (300, 100, 360, 400), None, 0.0)  # 상자 가로/세로 0.2
    out = draw_fall_view(src, [standing], "scan", FallJudgeConfig())

    assert color_pixels(out, POSTURE_COLORS[Posture.UPRIGHT]) > 0
    assert color_pixels(out, JOINT_COLOR) == 0
    assert color_pixels(out, BONE_COLOR) == 0


def test_jpeg_is_much_smaller_and_decodes_back():
    cv2 = pytest.importorskip("cv2")
    src = np.zeros((H, W, 3), np.uint8)
    drawn = draw_fall_view(src, [person(lying_keypoints())], "check")

    jpg = encode_fall_view_jpeg(drawn)

    assert jpg[:2] == b"\xff\xd8"  # JPEG 시작 표시
    assert len(jpg) < drawn.nbytes // 10  # 원본 사진보다 훨씬 작다
    back = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    assert back.shape == drawn.shape
