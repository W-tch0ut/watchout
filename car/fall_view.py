"""낙상 확인 화면: 손목 사진 위에 사람 네모·관절 점·뼈대 선·자세를 그린다 (#46, 상황판으로 보기).

자세 모델이 누구를 어떤 자세로 봤는지 사람이 실시간으로 보게 한다. 낙상 확인(둘러보기·다가가기·
확인)과 확정 뒤 따라 보기 동안 차 노드가 그린다. 네모 색은 그 사람의 자세 판단(car/fall_judge.py
read_posture)이다: 빨강 누움, 초록 서 있음/앉음, 노랑 모름.
그린 사진은 차 노드가 JPEG으로 줄여 ROS 토픽으로만 보내고 저장하지 않는다.

OpenCV 글꼴은 한글을 못 쓰므로 화면 글자는 영어·숫자만 쓴다.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from car.fall_judge import (
    KEYPOINT_COUNT,
    FallJudgeConfig,
    PoseObservation,
    Posture,
    PostureReading,
    read_posture,
)

# 자세 모델(COCO 17점) 뼈대: 얼굴, 팔, 몸통, 다리
SKELETON: tuple[tuple[int, int], ...] = (
    (0, 1), (0, 2), (1, 3), (2, 4),
    (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 6), (5, 11), (6, 12), (11, 12),
    (11, 13), (13, 15), (12, 14), (14, 16),
)  # fmt: skip

POSTURE_COLORS = {  # BGR
    Posture.LYING: (0, 0, 255),  # 빨강
    Posture.UPRIGHT: (0, 255, 0),  # 초록
    Posture.UNKNOWN: (0, 255, 255),  # 노랑
}
JOINT_COLOR = (255, 255, 0)  # 하늘색
BONE_COLOR = (255, 255, 255)  # 흰색
TEXT_COLOR = (0, 255, 255)  # 노랑
JOINT_RADIUS_PX = 4
LINE_PX = 2
FONT_SCALE = 0.6
LABEL_GAP_PX = 8
FALL_VIEW_JPEG_QUALITY = 90


def visible_joints(keypoints: np.ndarray | None, min_conf: float) -> list[tuple[int, int, int]]:
    """확신도가 min_conf 이상인 관절 (번호, x, y). 관절이 없으면 빈 목록."""
    if keypoints is None:
        return []
    kp = np.asarray(keypoints, dtype=float)
    if kp.shape != (KEYPOINT_COUNT, 3):
        return []
    return [(i, int(x), int(y)) for i, (x, y, c) in enumerate(kp) if c >= min_conf]


def skeleton_segments(
    keypoints: np.ndarray | None, min_conf: float
) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """양 끝 관절이 모두 보이는 뼈대 선 (시작점, 끝점)."""
    points = {i: (x, y) for i, x, y in visible_joints(keypoints, min_conf)}
    return [(points[a], points[b]) for a, b in SKELETON if a in points and b in points]


def posture_label(reading: PostureReading) -> str:
    """네모 위에 쓸 글자. 예: "lying tilt 78", "upright box 0.6", "unknown"."""
    name = reading.posture.value
    if reading.value is None:
        return name
    if reading.method == "tilt":
        return f"{name} tilt {reading.value:.0f}"
    return f"{name} {reading.method} {reading.value:.1f}"


def draw_fall_view(
    bgr: np.ndarray,
    people: Sequence[PoseObservation],
    status: str,
    config: FallJudgeConfig | None = None,
) -> np.ndarray:
    """원본은 그대로 두고, 사람마다 네모·뼈대·관절·자세 글자를 그린 새 사진을 돌려준다."""
    import cv2  # 차 컨테이너·PC에만 있다 (CI 3.10 검사에는 없다)

    cfg = config or FallJudgeConfig()
    out = bgr.copy()
    for person in people:
        reading = read_posture(person, cfg)
        color = POSTURE_COLORS[reading.posture]
        x0, y0, x1, y1 = (int(v) for v in person.box)
        cv2.rectangle(out, (x0, y0), (x1, y1), color, LINE_PX)
        for start, end in skeleton_segments(person.keypoints, cfg.min_keypoint):
            cv2.line(out, start, end, BONE_COLOR, LINE_PX)
        for _, x, y in visible_joints(person.keypoints, cfg.min_keypoint):
            cv2.circle(out, (x, y), JOINT_RADIUS_PX, JOINT_COLOR, -1)
        label = f"{posture_label(reading)} s{person.score:.2f}"
        (text_w, _), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, FONT_SCALE, LINE_PX)
        # 화면 오른쪽 끝에 걸린 사람도 글자가 잘리지 않게 안쪽으로 당긴다
        at = (max(min(x0, out.shape[1] - text_w - 2), 0), max(y0 - LABEL_GAP_PX, 16))
        cv2.putText(out, label, at, cv2.FONT_HERSHEY_SIMPLEX, FONT_SCALE, color, LINE_PX)
    cv2.putText(out, status, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, FONT_SCALE, TEXT_COLOR, LINE_PX)
    return out


def encode_fall_view_jpeg(bgr: np.ndarray, quality: int = FALL_VIEW_JPEG_QUALITY) -> bytes:
    """그린 사진을 JPEG으로 줄인다. 원본 사진(약 900KB)을 보내면 차 영상 서버가 다시 압축하느라
    상황판·녹화가 1초에 약 4장으로 끊겼다 (2026-12-16). JPEG은 영상 서버가 그대로 넘긴다."""
    import cv2

    ok, jpg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG으로 못 바꿨어요")
    return jpg.tobytes()
