"""'이리 와' 비컨 찾기 — 1초 동안 모은 화면들에서 '1초에 2번 깜빡이는 밝은 점' 을 찾아 각도로 바꾼다.

    res = find_beacon(frames, times, hfov_deg=60)
    res.found, res.angle_deg      # 찾았는지, 차 정면 기준 각도 (왼쪽 +, 팀 형식 #34 turn 과 같음)

NumPy 만 씀 (OpenCV · 헤일로 불필요) → 가짜 화면 배열로 시험하기 쉽고, 차 컨테이너(NumPy 1.26)에서도 그대로 돈다.
영상은 넘겨받은 배열만 보고 저장 · 전송하지 않는다.

판단 순서 (쉬운 말):
  1. 화면을 작은 칸(기본 8×8 픽셀)으로 나누고, 칸마다 '가장 밝은 값' 만 남긴다 → 작은 점도 사라지지 않음
  2. 칸마다 시간에 따른 밝기를 보고, 밝을 때와 어두울 때 차이(대비)가 큰 칸만 후보로
  3. 후보 칸의 켜짐/꺼짐이 바뀐 시각들로 '한 번 깜빡이는 데 걸린 시간(주기)' 을 재서 빠르기(Hz) 계산
  4. 빠르기가 2Hz 근처이고 일정해야 통과 (전등 = 안 바뀜, TV = 불규칙, 다른 깜빡임 = 빠르기가 다름)
  5. 너무 많은 칸이 한꺼번에 바뀌면 '카메라가 흔들림' 으로 보고 판단 안 함
  6. 통과한 칸 근처에서 '켜진 화면 평균 − 꺼진 화면 평균' 의 무게중심 → 가로 위치 → 각도
"""

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class BeaconConfig:
    blink_hz: float = 2.0  # 워치가 깜빡이는 빠르기 (1초에 2번)
    hz_tol: float = 0.5  # 허용 범위: 1.5 ~ 2.5 Hz
    period_spread: float = 0.30  # 주기들이 서로 30% 넘게 다르면 '불규칙' (TV 등)
    cell: int = 8  # 칸 크기 (픽셀). 작을수록 정밀, 클수록 빠름
    min_contrast: float = 40.0  # 켜짐-꺼짐 밝기 차이 최소값 (0~255)
    min_on_ratio: float = 0.2  # 켜져 있는 시간 비율 범위 (너무 짧거나 길면 깜빡임이 아님)
    max_on_ratio: float = 0.8
    max_active_ratio: float = 0.25  # 대비 큰 칸이 전체의 25% 넘으면 '흔들림'
    min_frames: int = 8  # 이보다 적으면 판단 안 함 (1초에 8장 이상 필요)
    half_tol: float = 0.45  # 켜짐·꺼짐 한 번의 길이가 '반 주기(0.25초)' 의 ±45% 안이어야 함
    min_separation: float = (
        3.0  # 켜짐 밝기와 꺼짐 밝기가 또렷이 두 무리로 나뉘어야 함 (움직이는 손은 중간값이 많음)
    )
    max_cells: int = 64  # 덩어리가 이 칸 수(8×8 칸이면 약 64×64 픽셀)보다 크면 워치가 아님
    ring: int = 3  # 덩어리 둘레 몇 칸까지 '주변' 으로 볼지
    ring_allow: int = 4  # 주변에서 허용하는 '밝기 바뀌는 칸' 수 (빛 번짐 정도)


@dataclass
class BeaconResult:
    found: bool
    angle_deg: float = 0.0  # 왼쪽 +, 오른쪽 − (카메라 정면 = 0)
    x_px: float = 0.0  # 화면 속 가로 위치
    y_px: float = 0.0
    hz: float = 0.0  # 잰 빠르기
    contrast: float = 0.0  # 켜짐-꺼짐 밝기 차이
    size_px: float = 0.0  # 점의 크기 (지름, 픽셀) — 거리 실험용
    candidates: int = 0  # 통과한 점 덩어리 수
    separation: float = 0.0  # 켜짐/꺼짐이 얼마나 또렷한지 (클수록 확실, 3 이상 통과)
    reason: str = ""  # 못 찾은 이유 (사람이 읽는 한국어)
    contrast_map: np.ndarray = field(default=None, repr=False)  # 칸별 대비 (화면 표시용)
    pass_map: np.ndarray = field(default=None, repr=False)  # 칸별 통과 여부
    debug: dict = field(
        default_factory=dict, repr=False
    )  # 단계별로 떨어진 칸 수 · 가장 밝게 바뀐 칸 자세히 (원인 찾기용)


def to_gray_max(frame):
    """색 화면 → 흑백. 평균 대신 R·G·B 중 '가장 밝은 값' (빨간/파란 화면도 밝게 잡히게)"""
    f = np.asarray(frame)
    return f.max(axis=2) if f.ndim == 3 else f


def block_max(gray, cell):
    """화면을 cell×cell 칸으로 나눠 칸마다 가장 밝은 값 → (칸 세로 수, 칸 가로 수)"""
    h, w = gray.shape[0] // cell * cell, gray.shape[1] // cell * cell
    g = gray[:h, :w]
    return g.reshape(h // cell, cell, w // cell, cell).max(axis=(1, 3))


def edge_times(series, times, lo, hi):
    """밝기 흐름에서 켜짐↔꺼짐이 바뀐 시각들. 중간 40~60% 구간은 무시(히스테리시스) → 잡음으로 떨리는 것 방지"""
    on_th, off_th = lo + 0.6 * (hi - lo), lo + 0.4 * (hi - lo)
    state = series[0] > (lo + hi) / 2
    states, edges = [state], []
    for i in range(1, len(series)):
        v = series[i]
        if not state and v > on_th:
            state = True
            edges.append((times[i - 1] + times[i]) / 2)  # 바뀐 시각 = 앞뒤 화면 사이
        elif state and v < off_th:
            state = False
            edges.append((times[i - 1] + times[i]) / 2)
        states.append(state)
    return edges, float(np.mean(states))


def blink_hz(edges, spread):
    """바뀐 시각들 → 빠르기(Hz). 같은 종류 바뀜(켜짐→켜짐) 사이 = 한 주기. 불규칙하면 None"""
    if len(edges) < 3:  # 한 주기도 못 봄
        return None
    periods = [edges[i + 2] - edges[i] for i in range(len(edges) - 2)]
    med = float(np.median(periods))
    if med <= 0 or max(abs(p - med) for p in periods) > spread * med:
        return None
    return 1.0 / med


def edges_look_like_blink(edges, t0, t1, hz, half_tol):
    """바뀐 횟수와 간격이 정말 'hz 로 깜빡임' 같은지.
    1초 동안 2Hz 면 4번 안팎으로 바뀌고, 바뀌는 간격이 늘 0.25초 근처여야 함"""
    expected = 2 * hz * (t1 - t0)
    if abs(len(edges) - expected) > 1.5:  # 너무 많이 / 적게 바뀜 → 잡음이나 다른 빠르기
        return False
    half = 1 / (2 * hz)
    gaps = np.diff(edges)
    return bool(len(gaps)) and bool(np.all(np.abs(gaps - half) <= half_tol * half))


def separation(series, mid):
    """켜짐 무리와 꺼짐 무리가 얼마나 또렷이 나뉘는지 (두 무리 평균 차이 ÷ 무리 안의 흔들림)"""
    on, off = series[series > mid], series[series <= mid]
    if len(on) < 2 or len(off) < 2:
        return 0.0
    # 평균 · 표준편차 대신 가운데값 · '가운데값에서 벗어난 정도' → 켜지는 순간의 반쯤 켜진 화면 몇 장에 휘둘리지 않음
    mad = lambda v: float(np.median(np.abs(v - np.median(v))))  # noqa: E731
    return float(
        (np.median(on) - np.median(off)) / (mad(on) + mad(off) + 2.0)
    )  # +2 = 아주 고른 값일 때 0 으로 나누기 방지


def median3(cells):
    """시간 방향으로 앞뒤 3장의 가운데값 → 한 장짜리 잡티(카메라가 켜지는 순간을 반쯤 찍은 화면 등) 없애기.
    2Hz 는 켜짐 · 꺼짐이 한 번에 7~8장(30장/초)이라 3장 가운데값으로는 깜빡임이 지워지지 않음"""
    if len(cells) < 3:
        return cells
    padded = np.concatenate([cells[:1], cells, cells[-1:]])
    return np.median(np.stack([padded[:-2], padded[1:-1], padded[2:]]), axis=0)


def remove_global_brightness(cells):
    """카메라 자동 밝기가 출렁이면 화면 전체가 같이 밝아졌다 어두워짐 → 화면마다 '전체 밝기 배율' 로 나눠 없앰.
    워치 점은 화면의 아주 작은 부분이라 전체 배율(가운데값)에 거의 영향을 주지 않음"""
    mean = cells.mean(axis=0)
    lit = mean > 20  # 너무 어두운 칸은 배율 계산에서 뺌 (잡음뿐)
    if lit.mean() < 0.05:  # 밝은 곳이 거의 없음 (어둡게 고정한 화면) → 출렁일 것도 없음
        return cells  # (이때 나누면 워치 점 자기 자신이 기준이 되어 지워짐)
    gain = np.median(cells[:, lit] / mean[lit], axis=1)  # 화면마다 '평소보다 몇 배 밝은가'
    return cells / np.clip(gain, 0.2, 5.0)[:, None, None]


def pixel_to_angle(x_px, width, hfov_deg, fx=None, cx=None):
    """화면 가로 위치 → 각도 (왼쪽 +). fx·cx 는 체스판 보정값, 없으면 화각으로 계산"""
    if fx is None:
        fx = (width / 2) / math.tan(math.radians(hfov_deg) / 2)
    if cx is None:
        cx = width / 2
    return math.degrees(math.atan((cx - x_px) / fx))


def _clusters(mask):
    """통과한 칸들을 붙어 있는 덩어리로 묶기 (상하좌우 이웃) → [[(y,x),...], ...]"""
    seen, groups = np.zeros_like(mask, bool), []
    for y, x in zip(*np.nonzero(mask), strict=False):
        if seen[y, x]:
            continue
        stack, g = [(y, x)], []
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            g.append((cy, cx))
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if (
                    0 <= ny < mask.shape[0]
                    and 0 <= nx < mask.shape[1]
                    and mask[ny, nx]
                    and not seen[ny, nx]
                ):
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        groups.append(g)
    return groups


def is_isolated(group, active, cfg):
    """워치는 '혼자 떨어진 작은 점'. 덩어리가 너무 크거나, 바로 옆에 2Hz 가 아닌데 밝기가 바뀌는 칸이
    많으면 (= 움직이는 손 · 물체의 일부) 비컨이 아님"""
    if len(group) > cfg.max_cells:
        return False
    ys, xs = [p[0] for p in group], [p[1] for p in group]
    m = cfg.ring
    y0, y1 = max(min(ys) - m, 0), max(ys) + m + 1
    x0, x1 = max(min(xs) - m, 0), max(xs) + m + 1
    others = int(active[y0:y1, x0:x1].sum()) - len(group)  # 덩어리 밖인데 밝기가 바뀌는 칸
    return others <= max(cfg.ring_allow, len(group))


def find_beacon(frames, times, hfov_deg=60.0, cfg=None, fx=None, cx=None):
    """frames: 화면 배열 목록 (흑백 또는 색), times: 각 화면 시각(초). 같은 카메라·같은 크기여야 함"""
    cfg = cfg or BeaconConfig()
    if len(frames) < cfg.min_frames:
        return BeaconResult(
            False, reason=f"화면이 너무 적음 ({len(frames)}장 < {cfg.min_frames}장)"
        )
    times = np.asarray(times, float)
    grays = [to_gray_max(f) for f in frames]
    width = grays[0].shape[1]
    cells = np.stack([block_max(g, cfg.cell) for g in grays]).astype(
        np.float32
    )  # (시간, 칸 세로, 칸 가로)
    cells = remove_global_brightness(cells)  # 자동 밝기 출렁임 없애기
    cells = median3(cells)  # 한 장짜리 잡티 없애기

    lo = np.percentile(cells, 10, axis=0)  # 칸마다 '어두울 때' 밝기
    hi = np.percentile(cells, 90, axis=0)  # 칸마다 '밝을 때' 밝기
    contrast = hi - lo
    active = contrast >= cfg.min_contrast
    dbg = {
        "active": int(active.sum()),
        "fps": round((len(times) - 1) / max(times[-1] - times[0], 1e-6), 1),
        "hz": 0,
        "pattern": 0,
        "duty": 0,
        "sep": 0,
        "pass": 0,
        "top": [],
    }
    res_maps = dict(contrast_map=contrast, pass_map=np.zeros_like(active), debug=dbg)

    if active.mean() > cfg.max_active_ratio:
        return BeaconResult(
            False, reason=f"화면 전체가 바뀜 (흔들림 의심, {active.mean():.0%} 칸)", **res_maps
        )
    if not active.any():
        return BeaconResult(False, reason="밝기가 바뀌는 곳이 없음", **res_maps)

    passed = np.zeros_like(active)
    hz_map = np.zeros(active.shape, np.float32)
    top = set(
        map(tuple, np.argwhere(active)[np.argsort(-contrast[active])][:3])
    )  # 가장 많이 바뀐 3칸은 자세히 기록
    for y, x in zip(*np.nonzero(active), strict=False):
        edges, on_ratio = edge_times(cells[:, y, x], times, lo[y, x], hi[y, x])
        hz = blink_hz(edges, cfg.period_spread)
        sep = separation(cells[:, y, x], (lo[y, x] + hi[y, x]) / 2)
        if (y, x) in top:
            dbg["top"].append(
                {
                    "xy": (int(x * cfg.cell), int(y * cfg.cell)),
                    "contrast": round(float(contrast[y, x])),
                    "edges": len(edges),
                    "gaps": [round(float(g), 2) for g in np.diff(edges)],
                    "hz": None if hz is None else round(hz, 2),
                    "on": round(on_ratio, 2),
                    "sep": round(sep, 1),
                }
            )
        if hz is None or abs(hz - cfg.blink_hz) > cfg.hz_tol:
            dbg["hz"] += 1
            continue  # 안 깜빡임 / 불규칙 / 빠르기 다름
        if not edges_look_like_blink(edges, times[0], times[-1], cfg.blink_hz, cfg.half_tol):
            dbg["pattern"] += 1
            continue  # 바뀐 횟수 · 간격이 깜빡임답지 않음
        if not cfg.min_on_ratio <= on_ratio <= cfg.max_on_ratio:
            dbg["duty"] += 1
            continue
        if sep < cfg.min_separation:
            dbg["sep"] += 1
            continue  # 켜짐/꺼짐이 또렷하지 않음 (움직이는 물체)
        passed[y, x], hz_map[y, x] = True, hz
        dbg["pass"] += 1
    # 원인 찾기용: 2Hz 와 가장 닮은 칸 (주파수 성분) 의 밝기 흐름을 그대로 기록
    act = np.argwhere(active)
    if len(act):
        sig = cells[:, act[:, 0], act[:, 1]]
        sig = sig - sig.mean(axis=0)
        wave = np.exp(-2j * np.pi * cfg.blink_hz * times)[:, None]
        like = (
            np.abs((sig * wave).sum(axis=0))
            * 2
            / len(times)
            / np.maximum(contrast[act[:, 0], act[:, 1]] / 2, 1)
        )
        k = int(np.argmax(like))
        by, bx = act[k]
        edges, on_ratio = edge_times(cells[:, by, bx], times, lo[by, bx], hi[by, bx])
        dbg["best2hz"] = {
            "xy": (int(bx * cfg.cell), int(by * cfg.cell)),
            "like": round(float(like[k]), 2),
            "contrast": round(float(contrast[by, bx])),
            "edges": len(edges),
            "gaps": [round(float(g), 2) for g in np.diff(edges)],
            "on": round(on_ratio, 2),
            "sep": round(separation(cells[:, by, bx], (lo[by, bx] + hi[by, bx]) / 2), 1),
            "series": [int(v) for v in cells[:, by, bx]],
        }
    res_maps["pass_map"] = passed
    if not passed.any():
        return BeaconResult(False, reason="깜빡이는 빛은 있지만 2Hz 가 아님", **res_maps)

    groups = [g for g in _clusters(passed) if is_isolated(g, active, cfg)]
    if not groups:
        return BeaconResult(
            False, reason="2Hz 로 바뀌는 곳이 있지만 주변도 같이 움직임 (손 · 물체)", **res_maps
        )
    best = max(groups, key=lambda g: max(contrast[p] for p in g))  # 가장 또렷한 덩어리
    ys, xs = [p[0] for p in best], [p[1] for p in best]
    c = cfg.cell
    y0, y1 = max(min(ys) - 1, 0) * c, (max(ys) + 2) * c  # 덩어리 + 둘레 한 칸
    x0, x1 = max(min(xs) - 1, 0) * c, (max(xs) + 2) * c

    # 켜진 화면 평균 − 꺼진 화면 평균 → 깜빡이는 픽셀만 밝게 남음
    peak = max(best, key=lambda p: contrast[p])
    series = cells[:, peak[0], peak[1]]
    mid = (lo[peak] + hi[peak]) / 2
    on_idx, off_idx = series > mid, series <= mid
    stack = np.stack([g[y0:y1, x0:x1] for g in grays]).astype(np.float32)
    diff = np.clip(stack[on_idx].mean(axis=0) - stack[off_idx].mean(axis=0), 0, None)
    strong = diff >= diff.max() / 2  # 가장 밝게 바뀐 곳의 절반 이상만 = 점
    wy, wx = np.nonzero(strong)
    wts = diff[strong]
    x_px = x0 + float((wx * wts).sum() / wts.sum()) + 0.5
    y_px = y0 + float((wy * wts).sum() / wts.sum()) + 0.5
    size_px = 2 * math.sqrt(strong.sum() / math.pi)  # 같은 넓이의 원 지름

    return BeaconResult(
        True,
        angle_deg=pixel_to_angle(x_px, width, hfov_deg, fx, cx),
        x_px=x_px,
        y_px=y_px,
        hz=float(np.median([hz_map[p] for p in best])),
        contrast=float(contrast[peak]),
        size_px=size_px,
        candidates=len(groups),
        separation=separation(series, mid),
        **res_maps,
    )
