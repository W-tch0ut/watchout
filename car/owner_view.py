"""이리 와 빛 찾기 화면: 손목 사진 위에 사람 네모·빛 원을 그린다 (#208, 상황판으로 보기).

빛 찾기가 무엇을 사람·빛으로 봤는지 사람이 실시간으로 보게 한다. 차가 엉뚱한 깜빡임을 빛으로
보는 일이 있어서(2026-12-10 실물: 사람 얼굴·발 근처에서 1.5~2.3Hz)
그 자리를 눈으로 확인하려고 만든다.
그린 사진은 차 노드가 ROS 토픽으로만 보내고 저장하지 않는다.

OpenCV 글꼴은 한글을 못 쓰므로 화면 글자는 영어·숫자만 쓴다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

Box = tuple[float, float, float, float]

PERSON_COLOR = (0, 255, 0)  # BGR 초록
BEACON_COLOR = (0, 0, 255)  # 빨강
TEXT_COLOR = (0, 255, 255)  # 노랑
BEACON_RADIUS_PX = 22
LINE_PX = 2
FONT_SCALE = 0.6


@dataclass(frozen=True)
class BeaconMark:
    """그릴 빛 하나 (find_beacon 결과 중 화면에 쓸 숫자)."""

    x_px: float
    y_px: float
    hz: float
    size_px: float
    contrast: float


def draw_owner_view(
    bgr: np.ndarray,
    people: Sequence[Box],
    beacon: BeaconMark | None,
    status: str,
) -> np.ndarray:
    """원본은 그대로 두고, 사람 네모·빛 원·상태 글자를 그린 새 사진을 돌려준다."""
    import cv2  # 차 컨테이너·PC에만 있다 (CI 3.10 검사에는 없다)

    out = bgr.copy()
    for x0, y0, x1, y1 in people:
        cv2.rectangle(out, (int(x0), int(y0)), (int(x1), int(y1)), PERSON_COLOR, LINE_PX)
    if beacon is not None:
        center = (int(beacon.x_px), int(beacon.y_px))
        cv2.circle(out, center, BEACON_RADIUS_PX, BEACON_COLOR, LINE_PX + 1)
        label = f"{beacon.hz:.1f}Hz {beacon.size_px:.0f}px c{beacon.contrast:.0f}"
        below = (center[0] - BEACON_RADIUS_PX, center[1] + BEACON_RADIUS_PX + 18)
        cv2.putText(out, label, below, cv2.FONT_HERSHEY_SIMPLEX, FONT_SCALE, BEACON_COLOR, LINE_PX)
    cv2.putText(out, status, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, FONT_SCALE, TEXT_COLOR, LINE_PX)
    return out
