"""손목 카메라 사진에서 색 덩어리로 물체 찾기 (AI 대신, 16 보정 · 26 집기 시험이 같이 씀).

위에서 본 물체를 AI 가 잘못 부르는 일이 많아서 (2026-11-30) 보정 · 시험은 색으로 한다.
    hits = find_color(frame, "orange", near=(136, 268))   # [{"name": "color", "box": ...}] 또는 []

2026-12-03: 주황 범위가 빨강까지 포함하고 '가장 큰 덩어리' 를 골라서, 근처의 빨간 물체를 주황 막대로
착각해 위치 맞춤이 6cm 넘게 튐 → 주황만 · '있어야 할 자리(near)' 에 가장 가까운 덩어리로 바꿈.
"""

import cv2
import numpy as np

from vision.orient import axis_of

# 색 이름 → HSV 범위들 (OpenCV 색상 0~180). 주황 막대 실측 색상 8~14 (가운데 13, 차 위 사진 6장)
COLORS = {
    "orange": [((7, 100, 80), (22, 255, 255))],
    "red": [((0, 120, 80), (6, 255, 255)), ((165, 120, 80), (180, 255, 255))],
    "blue": [((95, 120, 50), (130, 255, 255))],  # 파란 스펀지 공 (2026-12-02)
}


def color_mask(frame, color: str):
    """그 색인 픽셀만 255 인 흑백 그림 (작은 점 잡음은 지움)"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)  # 색을 '색상 · 진하기 · 밝기' 로
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for lo, hi in COLORS[color]:
        mask |= cv2.inRange(hsv, lo, hi)
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))


def find_color(frame, color: str = "orange", near=None, min_area: int = 1500, name: str = "color"):
    """색 덩어리 하나 → [{"name", "conf", "box", "area"}] (없으면 []).
    near=(u, v) 를 주면 그 화면 위치에 가운데가 가장 가까운 덩어리, 안 주면 가장 큰 덩어리"""
    contours, _ = cv2.findContours(
        color_mask(frame, color), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    blobs = [c for c in contours if cv2.contourArea(c) >= min_area]  # 너무 작으면 물체가 아님
    if not blobs:
        return []
    if near is None:
        c = max(blobs, key=cv2.contourArea)
    else:

        def dist(c):  # 덩어리 상자 가운데와 near 사이 거리 (픽셀)
            x, y, w, h = cv2.boundingRect(c)
            return np.hypot(x + w / 2 - near[0], y + h / 2 - near[1])

        c = min(blobs, key=dist)
    x, y, w, h = cv2.boundingRect(c)
    H, W = frame.shape[:2]
    # 색 덩어리 안을 채운 픽셀로 '길쭉한 방향' 재기 (손목 회전 맞춤용, vision/orient.py)
    fill = np.zeros((H, W), np.uint8)
    cv2.drawContours(fill, [c], -1, 255, -1)
    ys, xs = np.nonzero(fill)
    r = axis_of(np.column_stack([xs, ys]))
    angle, elong = r if r else (None, None)
    return [
        {
            "name": name,
            "conf": 1.0,
            "box": (x, y, x + w, y + h),
            "area": w * h / (W * H),
            "angle": angle,
            "elong": elong,
        }
    ]
