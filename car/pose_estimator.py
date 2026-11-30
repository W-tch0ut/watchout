"""헤일로(Hailo-8)로 사람 자세(COCO 17점) 찾기 — YOLOv8-Pose (#46).

모델 출력 풀기(parse_pose_outputs)는 하드웨어 없이 가짜 배열로 테스트한다. HailoPoseEstimator 는
차에서만 동작하며, hailo_platform 과 OpenCV 를 열 때(open) 불러온다 (person_detector 와 같은 방식).

YOLOv8-Pose 출력 (입력 640×640 기준, 칸 크기 stride 8·16·32 마다 세 묶음):
- 상자 (H, W, 64): 왼·위·오른·아래까지 거리를 16칸 확률로 (DFL) → 기댓값 × stride
- 사람 점수 (H, W, 1)
- 관절 (H, W, 51): 17점 × (x, y, 확신도). x = (값 × 2 + 칸 x 번호) × stride
점수 · 관절 확신도는 모델에 따라 sigmoid 가 이미 들어 있거나 아닐 수 있어,
0~1 밖 값이 있으면 sigmoid 를 씌운다.
⚠ 출력 모양 · 이름은 차에서 `python3 -m car.pose_check` 로 먼저 확인한다.

헤일로 주의: 지금 차의 커널에서는 create_infer_model 방식이 동작하지 않아 InferVStreams 방식을 쓴다.
영상은 차 안에서만 처리하고 저장하거나 보내지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from car.fall_detector import MIN_PERSON_SCORE, NUM_KEYPOINTS, Pose, PoseEstimator
from car.person_detector import Letterbox

# 헤일로 YOLOv8s-Pose 모델 (라즈베리파이 hailo-models 패키지). 없으면 --pose-model 로 경로를 준다
DEFAULT_POSE_MODEL_PATH = "/usr/share/hailo-models/yolov8s_pose_h8.hef"
DFL_BINS = 16  # 상자 거리 한 방향을 나눈 칸 수 (YOLOv8 reg_max)
BOX_CHANNELS = 4 * DFL_BINS
KPT_CHANNELS = NUM_KEYPOINTS * 3
NMS_IOU = 0.5  # 이보다 많이 겹치는 상자는 같은 사람으로 보고 하나만 남김
MAX_PEOPLE = 5


def _sigmoid_if_logits(values: np.ndarray) -> np.ndarray:
    """0~1 밖 값이 있으면 아직 sigmoid 전(로짓)으로 보고 0~1 로 바꾼다"""
    if values.size and (values.min() < 0.0 or values.max() > 1.0):
        return 1.0 / (1.0 + np.exp(-values))
    return values


def _dfl_distance(box: np.ndarray) -> np.ndarray:
    """(N, 64) → (N, 4) 왼·위·오른·아래 거리 (칸 단위). 16칸 확률의 기댓값"""
    bins = box.reshape(-1, 4, DFL_BINS)
    bins = np.exp(bins - bins.max(axis=2, keepdims=True))
    bins /= bins.sum(axis=2, keepdims=True)
    return (bins * np.arange(DFL_BINS, dtype=np.float32)).sum(axis=2)


def _group_by_stride(outputs: Mapping[str, np.ndarray], model_size: int):
    """출력들을 칸 크기(stride)별로 (상자, 점수, 관절) 묶음으로 나눈다. 이름 대신 모양으로 구분"""
    groups: dict[int, dict[str, np.ndarray]] = {}
    for array in outputs.values():
        a = np.asarray(array, dtype=np.float32)
        if a.ndim == 4:  # (1, H, W, C) → (H, W, C)
            a = a[0]
        if a.ndim != 3:
            continue
        h, w, c = a.shape
        kind = {BOX_CHANNELS: "box", 1: "score", KPT_CHANNELS: "kpt"}.get(c)
        if kind is None or h == 0:
            continue
        groups.setdefault(model_size // h, {})[kind] = a
    return {s: g for s, g in groups.items() if len(g) == 3}


def _nms(boxes: np.ndarray, scores: np.ndarray, iou: float) -> list[int]:
    """점수가 높은 순으로, 이미 고른 상자와 많이 겹치는 상자는 뺀다"""
    order, keep = list(np.argsort(-scores)), []
    while order and len(keep) < MAX_PEOPLE:
        i = order.pop(0)
        keep.append(i)
        rest = []
        for j in order:
            x0 = max(boxes[i, 0], boxes[j, 0])
            y0 = max(boxes[i, 1], boxes[j, 1])
            x1 = min(boxes[i, 2], boxes[j, 2])
            y1 = min(boxes[i, 3], boxes[j, 3])
            inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
            area_i = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
            area_j = (boxes[j, 2] - boxes[j, 0]) * (boxes[j, 3] - boxes[j, 1])
            if inter / max(area_i + area_j - inter, 1e-6) < iou:
                rest.append(j)
        order = rest
    return keep


def parse_pose_outputs(
    outputs: Mapping[str, np.ndarray],
    letterbox: Letterbox,
    image_width: int,
    image_height: int,
    min_score: float = MIN_PERSON_SCORE,
) -> list[Pose]:
    """YOLOv8-Pose 출력 → 원래 사진 픽셀 기준 자세 목록 (점수 높은 순, 겹친 사람은 하나로)"""
    all_boxes, all_scores, all_kpts = [], [], []
    for stride, g in _group_by_stride(outputs, letterbox.model_height).items():
        h, w, _ = g["score"].shape
        scores = _sigmoid_if_logits(g["score"].reshape(-1))
        picked = np.nonzero(scores >= min_score)[0]
        if picked.size == 0:
            continue
        gy, gx = np.divmod(picked, w)  # 칸 번호
        dist = _dfl_distance(g["box"].reshape(-1, BOX_CHANNELS)[picked]) * stride
        cx, cy = (gx + 0.5) * stride, (gy + 0.5) * stride
        boxes = np.stack([cx - dist[:, 0], cy - dist[:, 1], cx + dist[:, 2], cy + dist[:, 3]], 1)
        raw = g["kpt"].reshape(-1, NUM_KEYPOINTS, 3)[picked]
        kpts = np.empty_like(raw)
        kpts[:, :, 0] = (raw[:, :, 0] * 2.0 + gx[:, None]) * stride
        kpts[:, :, 1] = (raw[:, :, 1] * 2.0 + gy[:, None]) * stride
        kpts[:, :, 2] = _sigmoid_if_logits(raw[:, :, 2])
        all_boxes.append(boxes)
        all_scores.append(scores[picked])
        all_kpts.append(kpts)
    if not all_boxes:
        return []
    boxes, scores, kpts = (
        np.concatenate(all_boxes),
        np.concatenate(all_scores),
        np.concatenate(all_kpts),
    )
    poses = []
    for i in _nms(boxes, scores, NMS_IOU):
        k = kpts[i].astype(np.float64)
        k[:, 0] = np.clip(k[:, 0] / letterbox.scale, 0.0, image_width)  # 모델 입력 → 원래 사진 픽셀
        k[:, 1] = np.clip(k[:, 1] / letterbox.scale, 0.0, image_height)
        poses.append(Pose(keypoints=k, score=float(scores[i])))
    return poses


class HailoPoseEstimator(PoseEstimator):
    """헤일로(Hailo-8)로 YOLOv8-Pose. with 문으로 열고 닫는다 (HailoPersonDetector 와 같은 방식)."""

    def __init__(
        self, model_path: str = DEFAULT_POSE_MODEL_PATH, min_score: float = MIN_PERSON_SCORE
    ):
        self._model_path = model_path
        self._min_score = min_score
        self._stack = None
        self._pipeline = None
        self._input_name = ""
        self._model_height = 0
        self._model_width = 0

    def __enter__(self) -> HailoPoseEstimator:
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def open(self) -> None:
        from contextlib import ExitStack

        from hailo_platform import (
            HEF,
            ConfigureParams,
            FormatType,
            HailoStreamInterface,
            InferVStreams,
            InputVStreamParams,
            OutputVStreamParams,
            VDevice,
        )

        hef = HEF(self._model_path)
        info = hef.get_input_vstream_infos()[0]
        self._input_name = info.name
        self._model_height, self._model_width = info.shape[:2]
        stack = ExitStack()
        try:
            vdevice = stack.enter_context(VDevice())
            params = ConfigureParams.create_from_hef(hef, interface=HailoStreamInterface.PCIe)
            group = vdevice.configure(hef, params)[0]
            in_params = InputVStreamParams.make(group, format_type=FormatType.UINT8)
            out_params = OutputVStreamParams.make(group, format_type=FormatType.FLOAT32)
            self._pipeline = stack.enter_context(InferVStreams(group, in_params, out_params))
            stack.enter_context(group.activate(group.create_params()))
        except Exception:
            stack.close()
            raise
        self._stack = stack

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
        self._stack = None
        self._pipeline = None

    def infer_raw(self, image_bgr: np.ndarray) -> tuple[dict[str, np.ndarray], Letterbox]:
        """사진 → 모델 출력 그대로 (차에서 출력 모양 확인용)"""
        if self._pipeline is None:
            raise RuntimeError("estimator is not open")
        import cv2

        height, width = image_bgr.shape[:2]
        letterbox = Letterbox.fit(width, height, self._model_width, self._model_height)
        new_w, new_h = int(width * letterbox.scale), int(height * letterbox.scale)
        canvas = np.zeros((self._model_height, self._model_width, 3), dtype=np.uint8)
        canvas[:new_h, :new_w] = cv2.resize(
            cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), (new_w, new_h)
        )
        return self._pipeline.infer({self._input_name: canvas[np.newaxis]}), letterbox

    def estimate(self, image_bgr: np.ndarray) -> list[Pose]:
        outputs, letterbox = self.infer_raw(image_bgr)
        height, width = image_bgr.shape[:2]
        return parse_pose_outputs(outputs, letterbox, width, height, self._min_score)
