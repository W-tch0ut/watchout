"""Hailo-8 AI 가속기로 사람 · 물체 찾기 (자동차 Pi 전용).

    det = HailoDetector()             # config.HAILO_HEF 사용
    found = det.detect(frame)         # 결과 모양은 detector.Detector 와 똑같음
    det.close()

⚠️ 반드시 InferVStreams 방식만 쓴다.
   지금 자동차 Pi 커널에서는 create_infer_model 방식이 HAILO_STREAM_NOT_ACTIVATED 오류를 낸다.
   (예제: /home/ubuntu/shared/hailo/hailo_person_test.py 와 같은 방식)

모델(.hef)은 모델 안에서 상자 정리(NMS: 겹친 상자 중 가장 좋은 것만 남기기)까지 끝내서 준다.
결과: [사진][클래스 번호] → (개수, 5) 배열, 한 줄 = [y1, x1, y2, x2, 확신도] (0~1 비율)
"""

import contextlib

import cv2
import numpy as np

import config

# 기본 YOLO 모델이 아는 80가지 이름 (ultralytics 와 같은 이름 → config.TARGET_CLASSES 그대로 사용)
COCO_NAMES = [
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "airplane",
    "bus",
    "train",
    "truck",
    "boat",
    "traffic light",
    "fire hydrant",
    "stop sign",
    "parking meter",
    "bench",
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
    "backpack",
    "umbrella",
    "handbag",
    "tie",
    "suitcase",
    "frisbee",
    "skis",
    "snowboard",
    "sports ball",
    "kite",
    "baseball bat",
    "baseball glove",
    "skateboard",
    "surfboard",
    "tennis racket",
    "bottle",
    "wine glass",
    "cup",
    "fork",
    "knife",
    "spoon",
    "bowl",
    "banana",
    "apple",
    "sandwich",
    "orange",
    "broccoli",
    "carrot",
    "hot dog",
    "pizza",
    "donut",
    "cake",
    "chair",
    "couch",
    "potted plant",
    "bed",
    "dining table",
    "toilet",
    "tv",
    "laptop",
    "mouse",
    "remote",
    "keyboard",
    "cell phone",
    "microwave",
    "oven",
    "toaster",
    "sink",
    "refrigerator",
    "book",
    "clock",
    "vase",
    "scissors",
    "teddy bear",
    "hair drier",
    "toothbrush",
]


class HailoDetector:
    def __init__(self, hef_path=None, conf=None, names=None, shared=None):
        self.hef_path = str(hef_path or config.HAILO_HEF)
        self.conf = conf or config.CONFIDENCE
        self.names = names or COCO_NAMES  # 내가 학습한 모델이면 그 이름 목록을 넘김
        self.shared = config.HAILO_SHARED if shared is None else shared
        self._stack = None  # 열어 둔 Hailo 연결들 (닫을 때 한 번에 정리)

    # ── 열기 (첫 detect 때 자동으로) ────────────────────────────────────
    def _open(self):
        from hailo_platform import (  # 자동차 Pi 에만 있음
            HEF,
            ConfigureParams,
            FormatType,
            HailoStreamInterface,
            InferVStreams,
            InputVStreamParams,
            OutputVStreamParams,
            VDevice,
        )

        hef = HEF(self.hef_path)  # 모델 파일 읽기
        stack = contextlib.ExitStack()  # 연 순서 반대로 안전하게 닫아 줌
        try:
            if self.shared:  # 다른 모델 · 자동차 프로그램과 Hailo 를 '같이' 쓸 때
                from hailo_platform import HailoSchedulingAlgorithm

                params = VDevice.create_params()
                params.scheduling_algorithm = (
                    HailoSchedulingAlgorithm.ROUND_ROBIN
                )  # 모델들이 번갈아 칩 사용
                params.multi_process_service = (
                    True  # hailort 서비스가 칩을 나눠 줌 (Pi 본체에서 켜 둬야 함)
                )
                params.group_id = "SHARED"
                device = stack.enter_context(VDevice(params))
            else:
                device = stack.enter_context(VDevice())  # Hailo 칩 혼자 쓰기
            cfg = ConfigureParams.create_from_hef(hef, interface=HailoStreamInterface.PCIe)
            group = device.configure(hef, cfg)[0]  # 칩에 모델 올리기
            in_params = InputVStreamParams.make(
                group, format_type=FormatType.UINT8
            )  # 사진: 0~255 정수
            out_params = OutputVStreamParams.make(
                group, format_type=FormatType.FLOAT32
            )  # 결과: 소수
            self._pipe = stack.enter_context(
                InferVStreams(group, in_params, out_params)
            )  # ← InferVStreams 방식
            if not self.shared:  # 혼자 쓸 때만 직접 켬
                stack.enter_context(group.activate(group.create_params()))  # 모델 켜기
            # 공유 모드에서는 순서 관리자(스케줄러)가 알아서 켜고 끔 → 직접 activate 하면 오류
        except Exception:
            stack.close()  # 중간에 실패하면 연 것 다 닫기
            raise
        info = hef.get_input_vstream_infos()[0]
        self._in_name = info.name
        self._in_h, self._in_w = info.shape[0], info.shape[1]  # 모델 입력 크기 (보통 640×640)
        self._out_name = hef.get_output_vstream_infos()[0].name
        self._stack = stack

    # ── 사진 한 장 → 찾은 것들 ─────────────────────────────────────────
    def detect(self, frame):
        if self._stack is None:
            self._open()
        h, w = frame.shape[:2]
        img, scale, pad_x, pad_y = self._letterbox(frame)
        result = self._pipe.infer({self._in_name: np.expand_dims(img, 0)})  # 1장짜리 묶음으로 넣기
        per_class = result[self._out_name][0]  # 첫 번째(유일한) 사진의 결과
        out = []
        for cls, dets in enumerate(per_class):
            for y1, x1, y2, x2, score in np.asarray(dets).reshape(-1, 5):
                if score < self.conf:
                    continue
                # 모델 입력(여백 포함) 비율 → 원래 사진의 픽셀 좌표로 되돌리기
                bx1 = np.clip((x1 * self._in_w - pad_x) / scale, 0, w)
                bx2 = np.clip((x2 * self._in_w - pad_x) / scale, 0, w)
                by1 = np.clip((y1 * self._in_h - pad_y) / scale, 0, h)
                by2 = np.clip((y2 * self._in_h - pad_y) / scale, 0, h)
                out.append(
                    {
                        "name": self.names[cls] if cls < len(self.names) else str(cls),
                        "conf": round(float(score), 2),
                        "box": (int(bx1), int(by1), int(bx2), int(by2)),
                        "center": (
                            float((bx1 + bx2) / 2 / w),
                            float((by1 + by2) / 2 / h),
                        ),  # 일반 숫자로
                        "area": float((bx2 - bx1) * (by2 - by1) / (w * h)),
                    }
                )
        return out

    def _letterbox(self, frame):
        """비율을 유지한 채 모델 크기로 줄이고, 남는 곳은 회색 여백으로 채움 (찌그러지면 인식이 나빠짐)"""
        h, w = frame.shape[:2]
        scale = min(self._in_w / w, self._in_h / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        pad_x, pad_y = (self._in_w - nw) // 2, (self._in_h - nh) // 2
        canvas = np.full((self._in_h, self._in_w, 3), 114, dtype=np.uint8)
        rgb = cv2.cvtColor(
            cv2.resize(frame, (nw, nh)), cv2.COLOR_BGR2RGB
        )  # 카메라는 BGR, 모델은 RGB
        canvas[pad_y : pad_y + nh, pad_x : pad_x + nw] = rgb
        return np.ascontiguousarray(canvas), scale, pad_x, pad_y

    def close(self):
        """Hailo 칩 놓아주기 (다른 프로그램이 쓸 수 있게)"""
        if self._stack is not None:
            self._stack.close()
            self._stack = None
