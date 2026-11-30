"""카메라 쓰러짐 판단 (#46): 사람 자세 좌표(17점) → 누움 · 앉음 · 서 있음 → 쓰러짐 여부.

차의 낙상 확인 순서(car/fall_check.py run_fall_check)의 FallJudge 자리에 PoseFallJudge 를 끼운다.
자세 좌표를 얻는 일(PoseEstimator)과 판단 규칙을 나눠서, 판단 규칙은 가짜 좌표로 테스트한다.

자세 좌표: COCO 17점 (코·눈·귀·어깨·팔꿈치·손목·엉덩이·무릎·발목). 사진 픽셀 기준 (x, y, 확신도).
사진 좌표는 아래로 갈수록 y 가 커진다.

판단 규칙 (기준값은 CLAUDE.md "로봇카 판단 기준값" 의 쓰러짐 줄에 기록)
- 몸통 = 어깨 가운데 → 엉덩이 가운데. 세로에서 LYING_TORSO_DEG 넘게 기울면 누움
- 보이는 관절들이 가로로 넓고(LYING_ASPECT) 몸통도 LYING_ASPECT_TORSO_DEG 넘게 기울면 누움
- 몸통은 서 있는데 허벅지(엉덩이 → 무릎)가 SITTING_THIGH_DEG 넘게 누우면 앉음
- 나머지는 서 있음. 어깨나 엉덩이가 안 보이면 모름 (쓰러짐으로 보지 않음)

한계: 차 카메라는 바닥 가까이(약 10cm) 있어서, 사람이 카메라 쪽으로 머리·발을 두고 누우면
몸통이 세로로 짧게 보여 '누움' 을 놓칠 수 있다. 거리 사진으로 '바닥에서 몇 m 높이까지 몸이 있나'
를 더하면 보완된다 (다음 단계).
영상은 차 안에서만 처리하고 저장하거나 보내지 않는다.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

# COCO 17점 번호
NOSE = 0
L_SHOULDER, R_SHOULDER = 5, 6
L_HIP, R_HIP = 11, 12
L_KNEE, R_KNEE = 13, 14
NUM_KEYPOINTS = 17

# 판단 상태
LYING = "lying"
SITTING = "sitting"
STANDING = "standing"
UNKNOWN = "unknown"

# 기준값 — ⚠ 실제 쓰러진 자세로 맞추기 전 첫 값. 차에서 시험하며 조정하고 CLAUDE.md 에 기록한다
MIN_KEYPOINT_SCORE = 0.3  # 이보다 확신이 낮은 관절은 안 보인 것으로 본다
MIN_PERSON_SCORE = 0.5  # 사람 찾기 신뢰도 (#84 PersonApproach 와 같은 값)
LYING_TORSO_DEG = 60.0  # 몸통이 세로에서 이만큼 넘게 기울면 누움
LYING_ASPECT = 1.4  # 보이는 관절 범위의 가로 ÷ 세로 가 이 이상이면 '옆으로 넓다'
LYING_ASPECT_TORSO_DEG = 40.0  # 옆으로 넓을 때는 몸통이 이만큼만 기울어도 누움
SITTING_THIGH_DEG = 50.0  # 허벅지가 세로에서 이만큼 넘게 누우면 앉음
MOVE_RATIO = 0.08  # 두 사진 사이 관절이 몸통 길이의 8% 넘게 움직이면 '움직임'
MIN_MOVE_POINTS = 4  # 움직임을 보려면 두 사진에 함께 보이는 관절이 이만큼 있어야 함


@dataclass(frozen=True)
class Pose:
    """사람 한 명의 자세. keypoints 는 (17, 3) 배열: 픽셀 x, 픽셀 y, 확신도."""

    keypoints: np.ndarray
    score: float

    def point(self, index: int) -> np.ndarray | None:
        """관절 하나의 (x, y). 확신이 낮으면 None"""
        x, y, conf = self.keypoints[index]
        return np.array([x, y], dtype=np.float64) if conf >= MIN_KEYPOINT_SCORE else None

    def middle(self, left: int, right: int) -> np.ndarray | None:
        """왼쪽 · 오른쪽 관절의 가운데. 한쪽만 보이면 그쪽, 둘 다 안 보이면 None"""
        points = [p for p in (self.point(left), self.point(right)) if p is not None]
        return np.mean(points, axis=0) if points else None

    def visible(self) -> np.ndarray:
        """보이는 관절들의 (x, y) 목록 (N, 2)"""
        mask = self.keypoints[:, 2] >= MIN_KEYPOINT_SCORE
        return self.keypoints[mask, :2].astype(np.float64)

    def torso_length(self) -> float | None:
        shoulder, hip = self.middle(L_SHOULDER, R_SHOULDER), self.middle(L_HIP, R_HIP)
        if shoulder is None or hip is None:
            return None
        return float(np.hypot(*(hip - shoulder)))

    def area(self) -> float:
        """보이는 관절 범위의 넓이 (가장 가까운 사람 고르기용)"""
        pts = self.visible()
        if len(pts) < 2:
            return 0.0
        span = pts.max(axis=0) - pts.min(axis=0)
        return float(span[0] * span[1])


def angle_from_vertical(vector: np.ndarray) -> float:
    """선이 세로(위아래)에서 몇 도 기울었나. 0 = 똑바로 선 선, 90 = 가로로 누운 선"""
    dx, dy = abs(float(vector[0])), abs(float(vector[1]))
    return math.degrees(math.atan2(dx, dy))


def classify_posture(pose: Pose) -> str:
    """자세 → LYING · SITTING · STANDING · UNKNOWN"""
    shoulder = pose.middle(L_SHOULDER, R_SHOULDER)
    hip = pose.middle(L_HIP, R_HIP)
    if shoulder is None or hip is None:
        return UNKNOWN
    torso = hip - shoulder
    if np.hypot(*torso) < 1.0:  # 어깨와 엉덩이가 거의 겹침 = 좌표가 이상함
        return UNKNOWN
    torso_deg = angle_from_vertical(torso)
    if torso_deg >= LYING_TORSO_DEG:
        return LYING
    pts = pose.visible()
    width, height = pts.max(axis=0) - pts.min(axis=0)
    if height > 0 and width / height >= LYING_ASPECT and torso_deg >= LYING_ASPECT_TORSO_DEG:
        return LYING
    knee = pose.middle(L_KNEE, R_KNEE)
    if knee is not None and angle_from_vertical(knee - hip) >= SITTING_THIGH_DEG:
        return SITTING
    return STANDING


def choose_person(poses: list[Pose], min_score: float = MIN_PERSON_SCORE) -> Pose | None:
    """여러 사람 중 판단할 한 명: 신뢰도가 충분한 사람 중 화면에서 가장 크게 보이는(가까운) 사람"""
    candidates = [p for p in poses if p.score >= min_score]
    return max(candidates, key=Pose.area) if candidates else None


def pose_moving(first: Pose | None, second: Pose | None) -> bool | None:
    """두 사진 사이에 사람이 움직였나 (관절이 몸통 길이의 MOVE_RATIO 넘게 움직임).
    한쪽에 사람이 없거나 함께 보이는 관절이 적으면 None (모름)"""
    if first is None or second is None:
        return None
    both = (first.keypoints[:, 2] >= MIN_KEYPOINT_SCORE) & (
        second.keypoints[:, 2] >= MIN_KEYPOINT_SCORE
    )
    if int(both.sum()) < MIN_MOVE_POINTS:
        return None
    lengths = [n for n in (first.torso_length(), second.torso_length()) if n]
    if not lengths:
        return None
    shift = np.hypot(*(second.keypoints[both, :2] - first.keypoints[both, :2]).T)
    return bool(float(np.mean(shift)) / float(np.mean(lengths)) > MOVE_RATIO)


class PoseEstimator(ABC):
    @abstractmethod
    def estimate(self, image_bgr: np.ndarray) -> list[Pose]:
        """BGR 사진(높이, 너비, 3)에서 사람들의 자세를 찾는다."""


class PoseFallJudge:
    """FallJudge 자리에 끼우는 쓰러짐 판단: 사진 → 자세 → 가장 가까운 사람이 누웠나.

    사진이 없거나 사람이 안 보이면 False
    (쓰러짐을 확정하지 않는다: 워치 + 카메라 둘 다 맞을 때만)."""

    def __init__(self, estimator: PoseEstimator, min_person_score: float = MIN_PERSON_SCORE):
        self._estimator = estimator
        self._min_person_score = min_person_score
        self.last_posture = UNKNOWN  # 로그용: 마지막으로 본 자세

    def _person(self, frame: np.ndarray | None) -> Pose | None:
        if frame is None:
            return None
        return choose_person(self._estimator.estimate(frame), self._min_person_score)

    def judge(self, frame: np.ndarray | None) -> bool:
        person = self._person(frame)
        self.last_posture = classify_posture(person) if person is not None else UNKNOWN
        return self.last_posture == LYING

    def moving(self, first: np.ndarray | None, second: np.ndarray | None) -> bool | None:
        """두 사진의 자세로 움직임 판단 (사진 차이 대신). 모르면 None"""
        return pose_moving(self._person(first), self._person(second))
