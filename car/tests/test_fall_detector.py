"""fall_detector 테스트 (#46). 실제 사진 없이 가짜 자세 좌표로 판단 규칙과 이중 확인을 확인한다."""

import json

import numpy as np
import pytest

from car.fall_check import FallCheckSteps, run_fall_check
from car.fall_detector import (
    L_HIP,
    L_KNEE,
    L_SHOULDER,
    LYING,
    NOSE,
    NUM_KEYPOINTS,
    R_HIP,
    R_KNEE,
    R_SHOULDER,
    SITTING,
    STANDING,
    UNKNOWN,
    Pose,
    PoseEstimator,
    PoseFallJudge,
    angle_from_vertical,
    choose_person,
    classify_posture,
    pose_moving,
)
from demo import protocol


def make_pose(points: dict[int, tuple[float, float]], score: float = 0.9) -> Pose:
    """관절 번호 → (x, y) 픽셀. 적지 않은 관절은 안 보인 것(확신도 0)"""
    kpts = np.zeros((NUM_KEYPOINTS, 3))
    for index, (x, y) in points.items():
        kpts[index] = (x, y, 0.9)
    return Pose(keypoints=kpts, score=score)


# 서 있음: 어깨 → 엉덩이 → 무릎이 위아래로 곧게
STANDING_POSE = {
    NOSE: (320, 60),
    L_SHOULDER: (300, 100),
    R_SHOULDER: (340, 100),
    L_HIP: (305, 220),
    R_HIP: (335, 220),
    L_KNEE: (305, 320),
    R_KNEE: (335, 320),
}
# 의자에 앉음: 몸통은 곧고 허벅지가 앞으로 (가로)
SITTING_POSE = {**STANDING_POSE, L_KNEE: (390, 225), R_KNEE: (420, 230)}
# 바닥에 누움: 몸통이 가로
LYING_POSE = {
    NOSE: (60, 410),
    L_SHOULDER: (100, 400),
    R_SHOULDER: (100, 420),
    L_HIP: (250, 405),
    R_HIP: (250, 425),
    L_KNEE: (350, 405),
    R_KNEE: (350, 425),
}


def test_angle_from_vertical():
    assert angle_from_vertical(np.array([0.0, 10.0])) == pytest.approx(0.0)
    assert angle_from_vertical(np.array([10.0, 0.0])) == pytest.approx(90.0)
    assert angle_from_vertical(np.array([-10.0, -10.0])) == pytest.approx(45.0)


def test_standing_sitting_lying_are_told_apart():
    assert classify_posture(make_pose(STANDING_POSE)) == STANDING
    assert classify_posture(make_pose(SITTING_POSE)) == SITTING
    assert classify_posture(make_pose(LYING_POSE)) == LYING


def test_lying_with_head_on_the_right_is_still_lying():
    mirrored = {i: (640 - x, y) for i, (x, y) in LYING_POSE.items()}
    assert classify_posture(make_pose(mirrored)) == LYING


def test_leaning_torso_is_not_lying_unless_body_is_wide():
    # 몸통 50° 기울어짐(60° 미만) + 세로로 긴 몸 → 누움 아님
    leaning = {
        L_SHOULDER: (300, 100),
        R_SHOULDER: (310, 100),
        L_HIP: (360, 150),
        R_HIP: (370, 150),
        L_KNEE: (370, 300),
        R_KNEE: (380, 300),
    }
    assert classify_posture(make_pose(leaning)) != LYING
    # 같은 몸통 기울기라도 몸이 옆으로 넓게 펼쳐져 있으면 누움
    wide = {**leaning, L_KNEE: (520, 170), R_KNEE: (530, 175)}
    assert classify_posture(make_pose(wide)) == LYING


def test_unknown_when_shoulders_or_hips_are_not_visible():
    no_hips = {i: p for i, p in LYING_POSE.items() if i not in (L_HIP, R_HIP)}
    assert classify_posture(make_pose(no_hips)) == UNKNOWN


def test_low_confidence_keypoints_are_ignored():
    pose = make_pose(LYING_POSE)
    pose.keypoints[[L_HIP, R_HIP], 2] = 0.1  # 엉덩이가 흐릿하게 보임
    assert classify_posture(pose) == UNKNOWN


def test_one_side_visible_is_enough():
    # 옆으로 누워 왼쪽 어깨 · 엉덩이만 보임
    one_side = {L_SHOULDER: (100, 400), L_HIP: (250, 410), L_KNEE: (350, 410)}
    assert classify_posture(make_pose(one_side)) == LYING


def test_choose_person_prefers_big_confident_person():
    far = make_pose({i: (x / 3, y / 3) for i, (x, y) in STANDING_POSE.items()})  # 작게 보임 = 멂
    near = make_pose(LYING_POSE)
    unsure = make_pose({i: (x * 1.5, y) for i, (x, y) in LYING_POSE.items()}, score=0.2)

    assert choose_person([far, near, unsure]) is near
    assert choose_person([unsure]) is None
    assert choose_person([]) is None


def test_pose_moving():
    still = make_pose(LYING_POSE)
    tiny_shift = make_pose({i: (x + 2, y) for i, (x, y) in LYING_POSE.items()})
    big_shift = make_pose({i: (x + 30, y - 10) for i, (x, y) in LYING_POSE.items()})

    assert pose_moving(still, tiny_shift) is False  # 몸통 150px 의 1.3% → 숨 쉬는 정도
    assert pose_moving(still, big_shift) is True  # 몸통의 20% 넘게 움직임
    assert pose_moving(still, None) is None
    few = make_pose({L_SHOULDER: (100, 400), L_HIP: (250, 405)})
    assert pose_moving(few, few) is None  # 함께 보이는 관절이 너무 적음


class FakeEstimator(PoseEstimator):
    """사진 첫 칸의 값(표시)으로 미리 정한 자세를 돌려준다"""

    def __init__(self, by_marker: dict[int, list[Pose]]):
        self.by_marker = by_marker
        self.calls = 0

    def estimate(self, image_bgr):
        self.calls += 1
        return self.by_marker.get(int(image_bgr[0, 0, 0]), [])


def frame(marker: int) -> np.ndarray:
    image = np.zeros((4, 4, 3), dtype=np.uint8)
    image[0, 0, 0] = marker
    return image


def test_judge_says_fallen_only_for_lying_person():
    judge = PoseFallJudge(
        FakeEstimator({1: [make_pose(LYING_POSE)], 2: [make_pose(SITTING_POSE)], 3: []})
    )
    assert judge.judge(frame(1)) is True and judge.last_posture == LYING
    assert judge.judge(frame(2)) is False and judge.last_posture == SITTING
    assert judge.judge(frame(3)) is False and judge.last_posture == UNKNOWN  # 사람 안 보임
    assert judge.judge(None) is False  # 사진 없음


# ---------- 이중 확인: 워치 낙상 의심(fall 이벤트) + 카메라 판단이 둘 다 맞을 때만 확정 ----------

EVENT = protocol.FallEvent(ts=1796000000000, impact_g=3.4, source="sensor")


def run_check_with(frames: list[np.ndarray | None], estimator: FakeEstimator) -> dict:
    shots = iter(frames)
    sent = []
    steps = FallCheckSteps(
        status=lambda state, msg: None,
        approach=lambda: None,
        capture=lambda: next(shots),
        sleep=lambda s: None,
        publish_result=sent.append,
        encode_photo=lambda image: b"jpeg",
    )
    run_fall_check(EVENT, PoseFallJudge(estimator), steps)
    return json.loads(sent[0])


def test_watch_alert_and_lying_person_confirms_with_pose_movement():
    lying = make_pose(LYING_POSE)
    moved = make_pose({i: (x + 30, y) for i, (x, y) in LYING_POSE.items()})
    result = run_check_with([frame(1), frame(2)], FakeEstimator({1: [lying], 2: [moved]}))

    assert result["confirmed"] is True
    assert result["moving"] is True  # 자세 좌표로 본 움직임
    assert result["ts"] == EVENT.ts and result["impact_g"] == EVENT.impact_g


def test_watch_alert_but_camera_sees_person_sitting_is_not_confirmed():
    result = run_check_with([frame(1)], FakeEstimator({1: [make_pose(SITTING_POSE)]}))

    assert result["confirmed"] is False
    assert "photo_b64" not in result and "moving" not in result  # 확정이 아니면 사진 · 움직임 없음


def test_watch_alert_but_no_photo_is_not_confirmed():
    result = run_check_with([None], FakeEstimator({}))
    assert result["confirmed"] is False


def test_still_lying_person_is_reported_not_moving():
    lying = make_pose(LYING_POSE)
    result = run_check_with([frame(1), frame(1)], FakeEstimator({1: [lying]}))
    assert result["confirmed"] is True and result["moving"] is False
