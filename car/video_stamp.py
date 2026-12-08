"""출동 영상 화면에 블랙박스처럼 날짜·시간을 찍는다 (#199).

보호자가 받은 영상을 보며 "언제 찍힌 장면인지" 바로 알 수 있게 한다.
- 시간은 한국 시간(KST)으로 찍는다. 차 컨테이너 시계는 UTC라서 시간대를 코드에서 정한다
  (한국은 서머타임이 없어 +9시간 고정).
- 왼쪽 아래에 흰 글씨 + 검은 테두리로 찍어, 밝은 바닥·어두운 방 어디서든 읽힌다.
- 글씨 크기는 화면 높이에 맞춰 바뀐다(320×240 사진에서도, 640×480 영상에서도 같은 비율).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

KST = timezone(timedelta(hours=9), "KST")
STAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

# 480줄 화면에서 글씨 크기 0.7·굵기 2가 읽기 좋았다. 다른 높이는 이 비율로 줄이고 늘린다.
_BASE_HEIGHT_PX = 480
_BASE_FONT_SCALE = 0.7
_BASE_THICKNESS = 2
_OUTLINE_EXTRA = 2  # 검은 테두리는 흰 글씨보다 이만큼 굵게
_MARGIN_RATIO = 0.03  # 화면 가장자리에서 띄우는 거리 (화면 높이 대비)
_WHITE = (255, 255, 255)
_BLACK = (0, 0, 0)


def format_stamp(epoch_s: float) -> str:
    """유닉스 시간(초) → 한국 시간 글자. 예: 1796700000 → '2026-12-08 12:20:00'."""
    return datetime.fromtimestamp(epoch_s, tz=KST).strftime(STAMP_FORMAT)


def stamp_time(frame: np.ndarray, epoch_s: float) -> np.ndarray:
    """BGR 화면 왼쪽 아래에 날짜·시간을 찍어 같은 배열을 돌려준다 (복사하지 않고 그 위에 그림)."""
    if frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        raise ValueError("frame must be an (H, W, 3) uint8 BGR image")
    import cv2

    height = frame.shape[0]
    ratio = height / _BASE_HEIGHT_PX
    scale = _BASE_FONT_SCALE * ratio
    thickness = max(1, round(_BASE_THICKNESS * ratio))
    margin = max(2, round(height * _MARGIN_RATIO))
    origin = (margin, height - margin)
    text = format_stamp(epoch_s)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(frame, text, origin, font, scale, _BLACK, thickness + _OUTLINE_EXTRA, cv2.LINE_AA)
    cv2.putText(frame, text, origin, font, scale, _WHITE, thickness, cv2.LINE_AA)
    return frame
