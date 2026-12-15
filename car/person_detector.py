"""카메라 사진에서 사람 상자를 찾는다.

결과 해석(parse_person_boxes)은 하드웨어 없이 테스트한다. 헤일로를 쓰는 HailoPersonDetector는
차에서만 동작하며, hailo_platform과 OpenCV를 만들 때(open) 불러온다.

헤일로 주의: 지금 차의 커널에서는 create_infer_model 방식이 동작하지 않아 InferVStreams 방식을 쓴다.
영상은 차 안에서만 처리하고 저장하거나 보내지 않는다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

# COCO 데이터셋에서 사람의 번호
PERSON_CLASS_ID = 0
# 이보다 확신이 낮은 상자는 버린다. 바닥 반사 같은 잘못 찾은 상자는 보통 이보다 낮았다.
DEFAULT_MIN_SCORE = 0.5
DEFAULT_MODEL_PATH = "/home/ubuntu/shared/hailo/models/yolov8s_h8.hef"
NMS_VALUES_PER_BOX = 5  # y0, x0, y1, x1, score (0~1 비율)


@dataclass(frozen=True)
class PersonBox:
    """원래 사진 기준 픽셀 좌표의 사람 상자."""

    x0: float
    y0: float
    x1: float
    y1: float
    score: float

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class Letterbox:
    """원래 사진을 모델 입력 크기에 맞춘 방법. 비율을 지키며 줄이고 왼쪽 위에 붙인다."""

    scale: float
    model_width: int
    model_height: int

    @classmethod
    def fit(cls, image_width: int, image_height: int, model_width: int, model_height: int):
        scale = min(model_width / image_width, model_height / image_height)
        return cls(scale=scale, model_width=model_width, model_height=model_height)


def parse_person_boxes(
    per_class: Sequence[np.ndarray],
    letterbox: Letterbox,
    image_width: int,
    image_height: int,
    min_score: float = DEFAULT_MIN_SCORE,
) -> list[PersonBox]:
    """헤일로 NMS 결과(클래스별 [y0, x0, y1, x1, score] 목록)에서 사람 상자만 꺼낸다."""
    if len(per_class) <= PERSON_CLASS_ID:
        return []
    rows = np.asarray(per_class[PERSON_CLASS_ID], dtype=np.float32).reshape(-1, NMS_VALUES_PER_BOX)
    boxes = []
    for y0, x0, y1, x1, score in rows:
        if score < min_score:
            continue
        boxes.append(
            PersonBox(
                x0=_to_image(x0, letterbox.model_width, letterbox.scale, image_width),
                y0=_to_image(y0, letterbox.model_height, letterbox.scale, image_height),
                x1=_to_image(x1, letterbox.model_width, letterbox.scale, image_width),
                y1=_to_image(y1, letterbox.model_height, letterbox.scale, image_height),
                score=float(score),
            )
        )
    return boxes


def _to_image(ratio: float, model_size: int, scale: float, image_size: int) -> float:
    return float(min(max(ratio * model_size / scale, 0.0), image_size))


class PersonDetector(ABC):
    @abstractmethod
    def detect(self, image_bgr: np.ndarray) -> list[PersonBox]:
        """BGR 사진(높이, 너비, 3)에서 사람 상자를 찾는다."""


class HailoModel:
    """헤일로(Hailo-8)에 모델 하나를 올려 두고 사진을 넣는다. with 문으로 열고 닫는다.

    사람 찾기(HailoPersonDetector)와 자세 모델(car.pose_detector)이 같이 쓴다.
    헤일로는 한 프로그램(프로세스)만 열 수 있다.
    """

    def __init__(self, model_path: str):
        self._model_path = model_path
        self._stack = None
        self._pipeline = None
        self._input_name = ""
        self._model_height = 0
        self._model_width = 0

    def __enter__(self):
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

    def _infer(self, image_bgr: np.ndarray) -> tuple[dict, Letterbox]:
        """사진을 비율 지켜 줄여 왼쪽 위에 붙여 넣고 돌린다. (출력 이름 → 배열, 맞춘 방법)."""
        if self._pipeline is None:
            raise RuntimeError("detector is not open")
        import cv2

        height, width = image_bgr.shape[:2]
        letterbox = Letterbox.fit(width, height, self._model_width, self._model_height)
        new_w, new_h = int(width * letterbox.scale), int(height * letterbox.scale)
        canvas = np.zeros((self._model_height, self._model_width, 3), dtype=np.uint8)
        canvas[:new_h, :new_w] = cv2.resize(
            cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), (new_w, new_h)
        )
        return self._pipeline.infer({self._input_name: canvas[np.newaxis]}), letterbox


class HailoPersonDetector(HailoModel, PersonDetector):
    """헤일로로 YOLOv8 사람 찾기. with 문으로 열고 닫는다."""

    def __init__(self, model_path: str = DEFAULT_MODEL_PATH, min_score: float = DEFAULT_MIN_SCORE):
        super().__init__(model_path)
        self._min_score = min_score

    def detect(self, image_bgr: np.ndarray) -> list[PersonBox]:
        height, width = image_bgr.shape[:2]
        outputs, letterbox = self._infer(image_bgr)
        per_class = next(iter(outputs.values()))[0]
        return parse_person_boxes(per_class, letterbox, width, height, self._min_score)
