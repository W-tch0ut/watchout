"""손목 카메라 사진에서 물체가 '어느 방향으로 길쭉한지' (각도) 재기 — 손목 회전 맞춤용.

리모컨 · 휴대폰 · 안경 케이스는 길쭉해서, 집게가 긴 쪽을 물려고 하면 벌린 폭보다 길어 실패한다.
그래서 물체의 '긴 축' 각도를 재고, 집게 손가락이 그 축에 직각으로 닫히도록 손목을 돌린다 (arm_skills).

    add_angles(frame, hits)      # 찾은 물체마다 "angle"(도), "elong"(길쭉함) 을 붙여 줌
    hits[0]["angle"]             # 0 = 화면 오른쪽 방향, + = 화면에서 반시계로 돈 각도 (-90 ~ 90)
    hits[0]["elong"]             # 1.0 = 동그람 (컵 · 공), 2 이상 = 꽤 길쭉 (리모컨)

색으로 찾은 물체(color_find)는 색 덩어리 픽셀로, AI 상자(YOLO)는 상자 안 '윤곽선' 픽셀로 잰다.
윤곽선을 쓰면 투명 컵처럼 색이 없어도 테두리만 보이면 잴 수 있다 (동그라면 elong≈1 → 손목 안 돌림).
"""

import cv2
import numpy as np

MIN_POINTS = 30  # 점이 이보다 적으면 각도를 믿을 수 없음


def axis_of(points):
    """점들(N×2, x·y 픽셀)이 퍼진 방향 → (각도 도, 길쭉함). 점이 모자라면 None.
    주성분 분석(점들이 가장 길게 퍼진 방향 찾기)을 쓴다."""
    pts = np.asarray(points, float)
    if len(pts) < MIN_POINTS:
        return None
    pts = pts - pts.mean(axis=0)  # 가운데를 (0, 0) 으로
    cov = np.cov(pts.T)  # 가로 · 세로로 얼마나 퍼졌나 (2×2 표)
    vals, vecs = np.linalg.eigh(cov)  # 퍼진 정도가 작은 순서로 나옴
    if vals[0] <= 1e-9:
        return None
    vx, vy = vecs[:, 1]  # 가장 길게 퍼진 방향
    ang = float(np.degrees(np.arctan2(-vy, vx)))  # 화면 y 는 아래가 + 라서 뒤집음 → 반시계가 +
    return wrap90(ang), float(np.sqrt(vals[1] / vals[0]))


def wrap90(deg):
    """각도를 -90 ~ 90 으로 (긴 축은 180° 돌려도 같은 모양이라)"""
    return (deg + 90.0) % 180.0 - 90.0


def _blob(gray):
    """상자 안을 '밝은 쪽 / 어두운 쪽' 둘로 나눠(오츠 방법 = 밝기 기준선을 자동으로 정함),
    상자 가운데를 덮는 덩어리 하나를 꽉 채운 흑백 그림으로. 없으면 None.
    가운데를 덮는 쪽 = 물체 (AI 상자는 물체 위에 그려지므로). 버튼 · 글씨 구멍은 메움"""
    h, w = gray.shape
    _, dark = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    k = np.ones((7, 7), np.uint8)
    best = None
    for mask in (dark, 255 - dark):  # 어두운 물체 · 밝은 물체 둘 다 시도
        m = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)  # 버튼 사이 틈 메우기
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)  # 바닥 얼룩 점 지우기
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            if area < 0.08 * h * w:  # 상자의 8% 도 안 되면 물체가 아님
                continue
            one = np.zeros_like(gray)
            cv2.drawContours(one, [c], -1, 255, -1)
            edge = np.concatenate([one[0], one[-1], one[:, 0], one[:, -1]])
            if (edge > 0).mean() > 0.6:  # 상자 테두리를 대부분 덮음 = 물체를 둘러싼 바닥
                continue
            if cv2.pointPolygonTest(c, (w / 2, h / 2), False) < 0:
                continue  # 상자 가운데를 안 덮음
            if best is None or area > best[0]:
                best = (area, c)
    if best is None:
        return None
    fill = np.zeros_like(gray)
    cv2.drawContours(fill, [best[1]], -1, 255, -1)  # 덩어리 안을 꽉 채움 (구멍 없음)
    return fill


def box_points(frame, box, pad=0.03):
    """AI 상자 안 물체의 픽셀 좌표 → 이 점들이 퍼진 방향 = 물체 방향.
    ① 바닥과 밝기가 다른 물체(리모컨 · 휴대폰): 물체 덩어리 전체 (버튼 · 글씨에 흔들리지 않음, 2026-12-07 실물)
    ② 덩어리를 못 찾으면(투명 컵 등): 윤곽선 픽셀"""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    x1, y1 = int(max(0, x1 - px)), int(max(0, y1 - py))
    x2, y2 = int(min(W, x2 + px)), int(min(H, y2 + py))
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return np.empty((0, 2))
    gray = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (5, 5), 0)  # 잡음 줄이기
    fill = _blob(gray)
    if fill is not None:
        ys, xs = np.nonzero(fill[::2, ::2])  # 2칸마다 한 점 (빠르게, 방향은 같음)
        return np.column_stack([xs * 2 + x1, ys * 2 + y1])
    edges = cv2.Canny(gray, 40, 120)  # 밝기가 확 바뀌는 곳 = 윤곽선
    ys, xs = np.nonzero(edges)
    return np.column_stack([xs + x1, ys + y1])  # 원래 사진 좌표로


def mean_axis(angles):
    """긴 축 각도 여러 개의 평균 (-90 ~ 90). 89° 와 -89° 는 거의 같은 방향이라
    그냥 평균내면 0° 가 되어 버림 → 각도를 두 배로 해서 평균낸 뒤 반으로 (축 평균 내는 표준 방법)"""
    a = np.radians(np.asarray(angles, float) * 2)
    return wrap90(float(np.degrees(np.arctan2(np.sin(a).mean(), np.cos(a).mean())) / 2))


# ── 손목 회전 계산 (보정값: scripts/41_roll_calib.py 가 grip_cam*.json 에 넣음) ──
#   good_axis_deg : 손목 0° 일 때, 집게가 '잘 집는' 방향으로 놓인 길쭉한 물체가 화면에서 보이는 각도
#   roll_k        : 손목을 +1° 돌리면 화면 속 물체 각도가 몇 ° 바뀌나 (카메라가 집게에 붙어 있으면 약 ±1)
ROLL_LIMIT = (
    90.0  # 손목은 -90 ~ 90° 안에서만 (전선 꼬임 방지. 긴 축은 180° 대칭이라 이 범위면 다 됨)
)
ROLL_DONE = 6.0  # 방향 차이가 이 각도 안이면 '맞음'
MIN_ELONG = 1.4  # 이보다 덜 길쭉하면 (컵 · 공) 방향이 없음 → 손목 안 돌림


def roll_target(angle, roll_now, calib):
    """지금 화면 속 물체 각도 + 지금 손목 각도 → (돌릴 손목 각도, 남은 차이). 보정 없으면 None"""
    if not calib or calib.get("good_axis_deg") is None or not calib.get("roll_k"):
        return None
    err = wrap90(angle - calib["good_axis_deg"])  # 잘 집는 방향과 몇 ° 어긋났나
    target = roll_now - err / calib["roll_k"]  # 손목을 돌리면 화면 각도가 roll_k 배로 바뀜
    target = (
        wrap90(target) if abs(target) > ROLL_LIMIT else target
    )  # 180° 돌려도 같은 집기 → 범위 안으로
    return float(np.clip(target, -ROLL_LIMIT, ROLL_LIMIT)), float(err)


def rotate_J(J, deg):
    """손목이 돌아 카메라도 돌았으면, '팔 이동 → 화면 이동' 표(J)도 화면에서 같은 만큼 돌아간다.
    deg = 화면 속에서 돈 각도 (반시계 +, = roll_k × 손목 각도). 화면 y 는 아래가 + 인 것을 반영한 회전"""
    t = np.radians(deg)
    c, s = np.cos(t), np.sin(t)
    return np.array([[c, s], [-s, c]]) @ np.asarray(J, float)


CENTER_PADS = (
    0.25,
    0.6,
    1.2,
)  # 가운데를 잴 때 AI 상자보다 넓게 봄. 덩어리가 잘라 낸 테두리에 닿으면 더 넓혀 다시


def blob_center(frame, box, pads=CENTER_PADS):
    """물체 덩어리 전체의 무게 중심 (u, v) 픽셀 + 화면 가장자리에 잘렸나. 덩어리를 못 찾으면 None.
    2026-12-07 영상: 상자 가운데로 맞추니 리모컨 끝(초록 버튼 쪽)을 잡아 들었을 때 기울어짐
    → 상자가 아니라 '물체 모양 전체' 의 가운데(무게 중심에 가까움)로 맞춤.
    AI 상자가 물체 일부만 덮을 수 있어서, 덩어리가 잘라 낸 사진 테두리에 닿으면 더 넓게 잘라 다시 잼"""
    got = None
    for pad in pads:
        got, touches = _blob_center_once(frame, box, pad)
        if got is None or not touches:
            break
    return got


def _blob_center_once(frame, box, pad):
    """한 번 재기 → (결과 또는 None, 덩어리가 '잘라 낸 테두리' 에 닿았나 = 더 넓게 봐야 하나)"""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    x1, y1 = int(max(0, x1 - px)), int(max(0, y1 - py))
    x2, y2 = int(min(W, x2 + px)), int(min(H, y2 + py))
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None, False
    gray = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    fill = _blob(gray)
    if fill is None:
        return None, False
    m = cv2.moments(fill, binaryImage=True)
    if m["m00"] == 0:
        return None, False
    cu, cv_ = (
        m["m10"] / m["m00"] + x1,
        m["m01"] / m["m00"] + y1,
    )  # 덩어리 무게 중심 (원래 사진 좌표)
    ys, xs = np.nonzero(fill)
    left, t, r, b = (
        xs.min() + x1,
        ys.min() + y1,
        xs.max() + x1,
        ys.max() + y1,
    )  # 덩어리 끝 (원래 사진 좌표)
    cut = bool(left <= 1 or t <= 1 or r >= W - 2 or b >= H - 2)  # 화면 밖으로 잘림
    touches = bool(
        (left <= x1 + 1 and x1 > 1)
        or (t <= y1 + 1 and y1 > 1)  # 잘라 낸 테두리(화면 끝 말고)에 닿음
        or (r >= x2 - 2 and x2 < W - 2)
        or (b >= y2 - 2 and y2 < H - 2)
    )
    end = _visible_end(np.column_stack([xs + x1, ys + y1]).astype(float), W, H)
    return ((float(cu), float(cv_)), cut, end), touches


END_SHARE = 0.03  # 긴 축 방향 맨 끝 3% 의 점들 평균 = '끝' 자리


def _visible_end(pts, W, H):
    """길쭉한 물체의 '화면 안에 보이는 쪽 끝' (u, v). 못 정하면 None.
    15cm 위에서 리모컨(21cm)은 화면보다 길어 한쪽 끝이 늘 잘림 → 잘린 덩어리의 무게 중심은 실제 가운데가 아님
    (2026-12-07 손목 사진: 빨간 점이 리모컨 위쪽 끝 초록 버튼에 찍힘 → 끝을 잡고 미끄러짐).
    안 잘린 끝은 물체와 똑같이 움직이므로, 보정 때 이 끝 자리를 기억하면 매번 같은 곳(가운데)을 잡음.
    두 끝 중 화면 가장자리에 안 닿은 쪽, 둘 다 같으면 오른쪽(u 큰 쪽)"""
    if len(pts) < 20:
        return None
    c = pts.mean(axis=0)
    _, vecs = np.linalg.eigh(np.cov((pts - c).T))
    d = vecs[:, -1]  # 긴 축 방향
    s = (pts - c) @ d  # 긴 축 위 자리
    n = max(3, int(len(pts) * END_SHARE))
    order = np.argsort(s)
    ends = [pts[order[:n]].mean(axis=0), pts[order[-n:]].mean(axis=0)]

    def edge(e_pts):
        return bool(
            (
                (e_pts[:, 0] <= 2)
                | (e_pts[:, 0] >= W - 3)  # noqa: E731
                | (e_pts[:, 1] <= 2)
                | (e_pts[:, 1] >= H - 3)
            ).mean()
            > 0.2
        )

    at_edge = [edge(pts[order[:n]]), edge(pts[order[-n:]])]
    if at_edge[0] != at_edge[1]:
        e = ends[1] if at_edge[0] else ends[0]  # 안 잘린 쪽
    else:
        e = max(ends, key=lambda p: p[0])  # 둘 다 보임/둘 다 잘림 → 오른쪽
    return float(e[0]), float(e[1])


def add_angles(frame, hits):
    """hits 의 물체마다 각도 · 가운데를 붙인다 (이미 있으면 그대로). 못 재면 angle=None.
    mass_px = 덩어리 무게 중심 (픽셀) (못 찾으면 안 붙임 → 위치 맞춤은 상자 가운데를 씀), cut = 화면 밖으로 잘림"""
    for h in hits:
        if "angle" not in h:
            r = axis_of(box_points(frame, h["box"]))
            h["angle"], h["elong"] = r if r else (None, None)
        if "mass_px" not in h:  # (이름 "center" 는 AI 가 이미 씀: 화면 비율 0~1)
            c = blob_center(frame, h["box"])
            if c is not None:
                h["mass_px"], h["cut"], h["end_px"] = c  # end_px = 안 잘린 쪽 끝 (긴 물체 기준점)
    return hits


def calib_at_roll(calib, roll):
    """손목 각도별 보정(by_roll)이 있으면, 지금 손목 각도에 맞는 target_px · J · good_axis_deg 를
    가까운 두 각도 사이 비율로 계산한 보정값 (손목 0° 는 맨 위 값). 없으면 None.
    2026-12-07: 손목 0° 보정만으로 손목을 돌리면 집게가 3cm 쯤 차 쪽에 내려감 → 각도마다 실제로 잼"""
    by = (calib or {}).get("by_roll")
    if not by:
        return None
    pts = {0.0: calib}
    pts.update({float(k): v for k, v in by.items()})
    rolls = sorted(pts)
    r = float(np.clip(roll, rolls[0], rolls[-1]))  # 잰 범위 밖은 끝 값 그대로
    hi = next(i for i, x in enumerate(rolls) if x >= r)
    lo = max(hi - 1, 0)
    a, b = rolls[lo], rolls[hi]
    t = 0.0 if b == a else (r - a) / (b - a)  # a 와 b 사이 어디쯤인가 (0~1)

    def mix(k):
        return ((1 - t) * np.asarray(pts[a][k], float) + t * np.asarray(pts[b][k], float)).tolist()  # noqa: E731

    out = dict(calib)
    out["target_px"], out["J"] = mix("target_px"), mix("J")
    if all(pts[x].get("good_axis_deg") is not None for x in (a, b)):
        ga, gb = pts[a]["good_axis_deg"], pts[b]["good_axis_deg"]
        out["good_axis_deg"] = wrap90(ga + t * wrap90(gb - ga))  # 각도는 짧은 쪽으로 섞음
    return out
