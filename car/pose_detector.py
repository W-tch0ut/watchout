"""카메라 사진에서 사람의 상자와 관절 17개를 찾는다 (#46, 쓰러짐 판단의 입력).

헤일로 자세 모델(YOLOv8s-pose, `yolov8s_pose_h8.hef`)은 사람 찾기 모델과 달리 칩 안에서
마지막 정리(상자 풀기·겹친 상자 지우기)를 하지 않고 날 값을 낸다. 그래서 여기서 푼다.

모델 출력 (2026-12-14 차에서 확인): 크기 셋(80×80, 40×40, 20×20 칸 = 8·16·32픽셀에 한 칸)마다
- 상자 64칸: 왼·위·오른·아래 거리마다 16칸. 소프트맥스 기댓값 = 칸 가운데에서 그쪽 끝까지(칸 단위)
- 점수 1칸: 사람일 확률 0~1 (칩이 이미 0~1로 바꿔 냄. 빈 화면에서 0.000)
- 관절 51칸: 관절 17개마다 x, y, 확신도. x = (값 × 2 + 칸 번호) × 칸 크기, 확신도는 시그모이드
  (Ultralytics YOLOv8-pose와 같은 풀이)

풀기(decode_pose)와 원래 사진 좌표로 바꾸기는 헤일로 없이 테스트한다. 헤일로를 쓰는
HailoPoseDetector는 차에서만 돈다. 영상은 차 안에서만 처리하고 저장하거나 보내지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from car.fall_judge import KEYPOINT_COUNT, PoseObservation
from car.person_detector import HailoModel, Letterbox

DEFAULT_POSE_MODEL_PATH = "/home/ubuntu/shared/hailo/models/yolov8s_pose_h8.hef"
# 누운 사람은 점수가 낮게 나와서(0.36~0.64) 쓰러짐 판단(FallJudge)과 같은 0.3에서 자른다.
DEFAULT_MIN_SCORE = 0.3
# 같은 사람을 두 번 찾은 상자를 지우는 겹침 기준 (Ultralytics 기본 0.7)
DEFAULT_IOU = 0.7
# 한 장에서 돌려줄 최대 사람 수 (집 안이라 넉넉함)
MAX_PEOPLE = 10
DFL_BINS = 16
BOX_CHANNELS = 4 * DFL_BINS
SCORE_CHANNELS = 1
KEYPOINT_CHANNELS = KEYPOINT_COUNT * 3


@dataclass(frozen=True)
class RawPose:
    """모델 입력(예: 640×640) 픽셀 좌표의 사람 한 명."""

    score: float
    box: tuple[float, float, float, float]
    keypoints: np.ndarray
    """(17, 3): x, y, 확신도"""


def decode_pose(
    outputs: Mapping[str, np.ndarray],
    model_size: int,
    min_score: float = DEFAULT_MIN_SCORE,
    iou: float = DEFAULT_IOU,
) -> list[RawPose]:
    """헤일로 날 출력(이름 → (1, H, W, C) 또는 (H, W, C)) → 점수 높은 순 사람 목록.

    출력 이름은 모델마다 다를 수 있어 모양(칸 수·채널 수)으로 짝을 짓는다.
    """
    levels = _group_by_grid(outputs)
    found: list[tuple[float, np.ndarray, np.ndarray]] = []
    for grid, parts in sorted(levels.items(), reverse=True):
        if set(parts) != {BOX_CHANNELS, SCORE_CHANNELS, KEYPOINT_CHANNELS}:
            raise ValueError(f"pose output at grid {grid} is incomplete: {sorted(parts)}")
        stride = model_size / grid
        found.extend(
            _decode_level(
                parts[BOX_CHANNELS],
                parts[SCORE_CHANNELS],
                parts[KEYPOINT_CHANNELS],
                stride,
                min_score,
            )
        )
    found.sort(key=lambda item: item[0], reverse=True)
    keep = _nms([box for _, box, _ in found], iou)
    return [
        RawPose(score=found[i][0], box=tuple(float(v) for v in found[i][1]), keypoints=found[i][2])
        for i in keep[:MAX_PEOPLE]
    ]


def _group_by_grid(outputs: Mapping[str, np.ndarray]) -> dict[int, dict[int, np.ndarray]]:
    levels: dict[int, dict[int, np.ndarray]] = {}
    for value in outputs.values():
        arr = np.asarray(value, dtype=np.float32)
        if arr.ndim == 4:
            arr = arr[0]
        if arr.ndim != 3 or arr.shape[0] != arr.shape[1]:
            raise ValueError(f"unexpected pose output shape {arr.shape}")
        levels.setdefault(arr.shape[0], {})[arr.shape[2]] = arr
    return levels


def _decode_level(
    box_raw: np.ndarray,
    score: np.ndarray,
    kpt_raw: np.ndarray,
    stride: float,
    min_score: float,
) -> list[tuple[float, np.ndarray, np.ndarray]]:
    rows, cols = np.nonzero(score[..., 0] >= min_score)
    if rows.size == 0:
        return []
    # 상자: 16칸 소프트맥스 기댓값 = 칸 가운데에서 왼·위·오른·아래 끝까지 거리 (칸 단위)
    logits = box_raw[rows, cols].reshape(-1, 4, DFL_BINS)
    logits = logits - logits.max(axis=2, keepdims=True)
    prob = np.exp(logits)
    prob /= prob.sum(axis=2, keepdims=True)
    dist = (prob * np.arange(DFL_BINS, dtype=np.float32)).sum(axis=2)
    cx, cy = cols + 0.5, rows + 0.5
    boxes = (
        np.stack([cx - dist[:, 0], cy - dist[:, 1], cx + dist[:, 2], cy + dist[:, 3]], axis=1)
        * stride
    )
    # 관절: (값 × 2 + 칸 번호) × 칸 크기, 확신도는 시그모이드
    kpts = kpt_raw[rows, cols].reshape(-1, KEYPOINT_COUNT, 3)
    xs = (kpts[..., 0] * 2.0 + cols[:, None]) * stride
    ys = (kpts[..., 1] * 2.0 + rows[:, None]) * stride
    conf = 1.0 / (1.0 + np.exp(-kpts[..., 2]))
    joints = np.stack([xs, ys, conf], axis=2).astype(np.float32)
    scores = score[rows, cols, 0]
    return [(float(scores[i]), boxes[i], joints[i]) for i in range(rows.size)]


def _nms(boxes: list[np.ndarray], iou: float) -> list[int]:
    """점수 높은 순으로 받은 상자에서 앞 상자와 많이 겹치는 상자를 뺀 번호들."""
    keep: list[int] = []
    for i, box in enumerate(boxes):
        if all(_iou(box, boxes[k]) <= iou for k in keep):
            keep.append(i)
    return keep


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return float(inter / union) if union > 0 else 0.0


def to_observations(
    poses: list[RawPose],
    letterbox: Letterbox,
    image_width: int,
    image_height: int,
    stamp: float,
) -> list[PoseObservation]:
    """모델 입력 좌표 → 원래 사진 픽셀 좌표 (사진은 비율 지켜 줄여 왼쪽 위에 붙였음)."""
    result = []
    for pose in poses:
        x0, y0, x1, y1 = (v / letterbox.scale for v in pose.box)
        kpts = pose.keypoints.copy()
        kpts[:, 0] = np.clip(kpts[:, 0] / letterbox.scale, 0.0, image_width)
        kpts[:, 1] = np.clip(kpts[:, 1] / letterbox.scale, 0.0, image_height)
        result.append(
            PoseObservation(
                score=pose.score,
                box=(
                    float(min(max(x0, 0.0), image_width)),
                    float(min(max(y0, 0.0), image_height)),
                    float(min(max(x1, 0.0), image_width)),
                    float(min(max(y1, 0.0), image_height)),
                ),
                keypoints=kpts,
                stamp=stamp,
            )
        )
    return result


class HailoPoseDetector(HailoModel):
    """헤일로로 YOLOv8s-pose. with 문으로 열고 닫는다 (사람 찾기와 동시에 열 수 없음)."""

    def __init__(
        self, model_path: str = DEFAULT_POSE_MODEL_PATH, min_score: float = DEFAULT_MIN_SCORE
    ):
        super().__init__(model_path)
        self._min_score = min_score

    def detect(self, image_bgr: np.ndarray, stamp: float) -> list[PoseObservation]:
        """BGR 사진(높이, 너비, 3)에서 사람들을 찾는다. stamp는 사진 시각(초)."""
        height, width = image_bgr.shape[:2]
        outputs, letterbox = self._infer(image_bgr)
        poses = decode_pose(outputs, self._model_width, self._min_score)
        return to_observations(poses, letterbox, width, height, stamp)
