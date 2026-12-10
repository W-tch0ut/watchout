"""이름표(표시)마다 실제로 일이 일어난 때 찾기 (#236). 순수 계산만 한다(파일·adb 없음).

실험하는 사람은 동작을 한 **뒤에** PC에서 이름표를 보낸다. 그래서 표시 시각보다 앞에서 찾는다.

- 찾는 범위: 표시 앞 BEFORE_S[종류]초 ~ 뒤 AFTER_S초. 앞 이름표보다 앞으로는 가지 않는다
  (그 일은 앞 이름표 몫이다).
- 낙상(fall): 충격 |a| > 1.6g(앞뒤 1초 중 가장 큰 칸, 1초 간격)마다 점수
  = 충격 크기 + 뒤 가만히(충격 0.5초 뒤부터 2.5초 동안 자이로 ≤ 0.8rad/s·|g−1| ≤ 0.3인 칸 수)
  + 손목 방향 바뀜(충격 1.5~0.5초 전 vs 1~3초 뒤 중력 방향) + 표시와 가까움.
  충격이 하나도 없으면(주저앉기처럼 부드러운 낙상) 크게 움직인 구간으로 대신 찾는다.
- `fall_demo` 표시(워치 "지금 넘어집니다" 버튼)는 "15초 안에 넘어진다"는 뜻이라 그 **뒤**를 본다.
  그 뒤 DEMO_LINK_S초 안에 온 이름표는 이 범위를 같이 쓰고, fall_demo는 따로 줄을 만들지 않는다.
- 일상(daily): 충격(큰 것일수록 위). 충격이 없는 곳은 크게 움직인 구간(자이로 0.3초 평균 > 2rad/s).
- 제스처(gesture): 움직임 구간(자이로 0.1초 평균 > 1rad/s, 0.3초보다 짧은 틈은 이음,
  길이 0.3~4초). 시작·끝을 돌려준다.
- 같은 일을 두 이름표가 가져가지 않게, 모든 (이름표, 후보)를 확신도 순으로 보며 하나씩 정한다.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass, field

import numpy as np

from tools.collect.session import FS, Mark, Session

# ── 기준값 ──
IMPACT_G = 1.6  # 충격 (FallDetector·train_export와 같음)
BEFORE_S = {"fall": 60.0, "daily": 30.0, "gesture": 15.0}  # 표시 앞으로 찾는 길이
AFTER_S = 2.0  # 표시 뒤로도 조금 본다 (말하면서 누른 경우)
PREV_MARK_MARGIN_S = 0.5  # 앞 이름표 시각보다 이만큼 앞까지는 봐 준다

FALL_DEMO = "fall_demo"  # 워치 "지금 넘어집니다" 버튼
DEMO_BEFORE_S = 3.0
DEMO_AFTER_S = 20.0  # "15초 안에 넘어짐" + 여유
DEMO_LINK_S = 90.0  # fall_demo 뒤 이 안에 온 이름표는 fall_demo 범위를 쓴다

STILL_DELAY_S = 0.5  # 충격 뒤 이만큼 지나서부터
STILL_S = 2.5  # 이 길이 동안 가만히 (FallDetector)
STILL_GYRO = 0.8  # rad/s
STILL_G = 0.3  # |g − 1|
ORIENT_PRE_S = (-1.5, -0.5)  # 충격 앞 중력 방향 (JoltDetector)
ORIENT_POST_S = (1.0, 3.0)  # 충격 뒤 중력 방향
ORIENT_FULL_DEG = 60.0  # 이만큼 바뀌면 방향 점수 만점
IMPACT_FULL_G = 3.0  # 이만큼 크면 충격 점수 만점

BURST_GYRO = 2.0  # rad/s, 0.3초 평균. 충격 없이 크게 움직임
BURST_SMOOTH_S = 0.3
GESTURE_GYRO = 1.0  # rad/s, 0.1초 평균
GESTURE_SMOOTH_S = 0.1
GESTURE_GAP_S = 0.3
GESTURE_MIN_S = 0.3
GESTURE_MAX_S = 4.0

SAME_EVENT_S = 1.0  # 이 안의 두 후보는 같은 일
TOP_N = 5  # 이름표마다 보여 줄 후보 수


@dataclass
class Candidate:
    source: str  # impact(충격) · burst(큰 움직임) · segment(제스처 구간)
    event_ms: int  # 일이 일어난 때 (충격 꼭대기 / 구간 시작)
    start_ms: int
    end_ms: int
    peak_ms: int
    offset_s: float  # 기준(표시 또는 fall_demo)에서 얼마나 떨어졌나, 앞이면 −
    peak_g: float
    peak_gyro: float
    still_s: float
    orient_deg: float
    confidence: float  # 0~1
    reason: str = ""

    @property
    def time_str(self) -> str:
        return clock(self.event_ms)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time_str"] = self.time_str
        return d


@dataclass
class Target:
    """이름표 하나와 찾을 범위"""

    label: str
    mark: Mark
    lo_ms: float
    hi_ms: float
    anchor_ms: float  # 떨어진 시간을 잴 기준
    anchor_word: str  # "표시" / "넘어짐 버튼"
    demo: bool = False


@dataclass
class MarkResult:
    label: str
    mark_ms: int
    kind: str
    lo_ms: int
    hi_ms: int
    anchor_ms: int
    candidates: list[Candidate] = field(default_factory=list)
    chosen: int | None = None
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "mark_ms": self.mark_ms,
            "mark_str": clock(self.mark_ms),
            "kind": self.kind,
            "lo_ms": self.lo_ms,
            "hi_ms": self.hi_ms,
            "anchor_ms": self.anchor_ms,
            "candidates": [c.to_dict() for c in self.candidates],
            "chosen": self.chosen,
            "note": self.note,
        }


def clock(ms: float) -> str:
    """epoch ms → "HH:MM:SS.s" (이 PC 시간대)"""
    t = dt.datetime.fromtimestamp(ms / 1000)
    return t.strftime("%H:%M:%S") + f".{t.microsecond // 100_000}"


# ── 신호 ──
def magnitudes(s: Session) -> tuple[np.ndarray, np.ndarray]:
    return np.linalg.norm(s.acc, axis=1), np.linalg.norm(s.gyr, axis=1)


def smooth(x: np.ndarray, seconds: float) -> np.ndarray:
    n = max(1, int(round(seconds * FS)))
    if len(x) == 0 or n == 1:
        return x.astype(float)
    return np.convolve(x, np.ones(n) / n, mode="same")


def impact_peaks(g: np.ndarray, lo: int, hi: int, thr: float = IMPACT_G) -> list[int]:
    """|a| > thr 이면서 앞뒤 1초 중 가장 큰 칸, 후보끼리 1초 간격 (train_export.candidates 규칙)"""
    idx: list[int] = []
    lo, hi = max(lo, 0), min(hi, len(g))
    for i in np.nonzero(g[lo:hi] > thr)[0] + lo:
        i = int(i)
        if g[i] == g[max(0, i - FS) : i + FS].max() and (not idx or i - idx[-1] >= FS):
            idx.append(i)
    return idx


def segments(mask: np.ndarray, gap: int = 0) -> list[tuple[int, int]]:
    """True 구간 [시작, 끝) 목록. gap 칸 이하의 틈은 이어 붙인다."""
    out: list[tuple[int, int]] = []
    if len(mask) == 0:
        return out
    m = np.concatenate([[False], mask.astype(bool), [False]])
    d = np.diff(m.astype(int))
    for s, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0], strict=True):
        s, e = int(s), int(e)
        if out and s - out[-1][1] <= gap:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def still_seconds(s: Session, i: int, g: np.ndarray, w: np.ndarray) -> float:
    """충격 i 뒤 STILL_DELAY_S부터 STILL_S 동안 가만히 있던 칸 수(초). 부분 점수"""
    a = i + int(STILL_DELAY_S * FS)
    b = min(a + int(STILL_S * FS), len(g))
    if a >= b:
        return 0.0
    ok = (w[a:b] <= STILL_GYRO) & (np.abs(g[a:b] - 1) <= STILL_G)
    return float(ok.sum()) / FS


def orient_change(s: Session, i: int) -> float:
    """충격 앞·뒤 중력 방향 사이 각도(도). 앞이나 뒤가 기록 밖이면 0"""

    def mean(span):
        a, b = i + int(span[0] * FS), i + int(span[1] * FS)
        if a < 0 or b > len(s.acc) or a >= b:
            return None
        return s.acc[a:b].mean(0)

    u, v = mean(ORIENT_PRE_S), mean(ORIENT_POST_S)
    if u is None or v is None:
        return 0.0
    c = float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9))
    return float(np.degrees(np.arccos(np.clip(c, -1.0, 1.0))))


# ── 이름표 → 찾을 범위 ──
def plan(marks: list[Mark], kind: str) -> list[Target]:
    before = BEFORE_S.get(kind, BEFORE_S["daily"])
    marks = sorted(marks, key=lambda m: m.t_ms)
    out: list[Target] = []
    prev_label_ms: float | None = None
    demo: Mark | None = None
    for k, m in enumerate(marks):
        if m.text == FALL_DEMO:
            nxt = marks[k + 1] if k + 1 < len(marks) else None
            linked = nxt is not None and nxt.text != FALL_DEMO
            if linked and (nxt.t_ms - m.t_ms) <= DEMO_LINK_S * 1000:
                demo = m  # 다음 이름표가 이 범위를 쓴다
                continue
            out.append(_demo_target(m.text, m, m))
            prev_label_ms, demo = m.t_ms, None
            continue
        if demo is not None:
            out.append(_demo_target(m.text, m, demo))
            demo = None
        else:
            lo = m.t_ms - before * 1000
            if prev_label_ms is not None:
                lo = max(lo, prev_label_ms - PREV_MARK_MARGIN_S * 1000)
            out.append(Target(m.text, m, lo, m.t_ms + AFTER_S * 1000, m.t_ms, "표시"))
        prev_label_ms = m.t_ms
    return out


def _demo_target(label: str, m: Mark, demo: Mark) -> Target:
    return Target(
        label,
        m,
        demo.t_ms - DEMO_BEFORE_S * 1000,
        demo.t_ms + DEMO_AFTER_S * 1000,
        demo.t_ms,
        "넘어짐 버튼",
        demo=True,
    )


# ── 후보 만들기 ──
def _when(offset_s: float, word: str) -> str:
    return f"{word} {abs(offset_s):.1f}초 {'전' if offset_s < 0 else '뒤'}"


def _near(t: Target, event_ms: float) -> float:
    """표시와 가까울수록 1. fall_demo 범위면 버튼 뒤에 일어난 것을 더 믿는다"""
    if t.demo:
        return 1.0 if event_ms >= t.anchor_ms else 0.5
    span = max(t.hi_ms - t.lo_ms, 1.0)
    return float(np.clip(1 - abs(event_ms - t.anchor_ms) / span, 0, 1))


def _bursts(w: np.ndarray, lo: int, hi: int, impacts: list[int]) -> list[tuple[int, int, int]]:
    """충격 없이 크게 움직인 구간 (시작, 끝, 자이로 꼭대기). 충격 1초 안은 뺀다"""
    sm = smooth(w, BURST_SMOOTH_S)
    out = []
    for a, b in segments(sm[lo:hi] > BURST_GYRO, gap=int(GESTURE_GAP_S * FS)):
        a, b = a + lo, b + lo
        if any(a - FS <= i < b + FS for i in impacts):
            continue
        out.append((a, b, a + int(np.argmax(w[a:b]))))
    return out


def candidates_for(s: Session, t: Target, kind: str) -> list[Candidate]:
    if len(s) == 0:
        return []
    g, w = magnitudes(s)
    lo = max(0, int(np.ceil((t.lo_ms - s.t0) / (1000 / FS))))
    hi = min(len(s), int((t.hi_ms - s.t0) / (1000 / FS)) + 1)
    if lo >= hi:
        return []
    ms = s.time_of
    out: list[Candidate] = []

    def make(source, ev, a, b, pk, still, deg, conf, reason) -> Candidate:
        off = (ms(ev) - t.anchor_ms) / 1000
        return Candidate(
            source,
            int(round(ms(ev))),
            int(round(ms(a))),
            int(round(ms(b))),
            int(round(ms(pk))),
            round(off, 2),
            round(float(g[pk]), 2),
            round(float(w[a : b + 1].max()), 2),
            round(still, 2),
            round(deg, 1),
            round(float(np.clip(conf, 0, 1)), 3),
            f"{_when(off, t.anchor_word)}, {reason}",
        )

    if kind == "gesture":
        sm = smooth(w, GESTURE_SMOOTH_S)
        for a, b in segments(sm[lo:hi] > GESTURE_GYRO, gap=int(GESTURE_GAP_S * FS)):
            a, b = a + lo, b + lo
            dur = (b - a) / FS
            if not GESTURE_MIN_S <= dur <= GESTURE_MAX_S:
                continue
            pk = a + int(np.argmax(w[a:b]))
            peak_w = float(w[pk])
            conf = 0.45 + 0.3 * min(peak_w / 5, 1) + 0.25 * _near(t, ms(a))
            reason = f"움직임 {dur:.1f}초, 자이로 최고 {peak_w:.1f}rad/s"
            out.append(make("segment", a, a, b - 1, pk, 0.0, 0.0, conf, reason))
        return _rank(out)

    impacts = impact_peaks(g, lo, hi)
    for i in impacts:
        near = _near(t, ms(i))
        imp = float(np.clip((g[i] - IMPACT_G) / (IMPACT_FULL_G - IMPACT_G), 0, 1))
        if kind == "fall":
            still = still_seconds(s, i, g, w)
            deg = orient_change(s, i)
            conf = (
                0.25 * imp
                + 0.3 * (still / STILL_S)
                + 0.3 * min(deg / ORIENT_FULL_DEG, 1)
                + 0.15 * near
            )
            reason = f"충격 {g[i]:.1f}g, 뒤 {still:.1f}초 가만히, 방향 {deg:.0f}° 바뀜"
        else:
            still, deg = 0.0, orient_change(s, i)
            conf = 0.45 + 0.4 * imp + 0.15 * near
            reason = f"충격 {g[i]:.1f}g"
        a, b = max(i - FS // 2, 0), min(i + FS // 2, len(g) - 1)
        out.append(make("impact", i, a, b, i, still, deg, conf, reason))

    if not impacts:  # 충격이 없으면 크게 움직인 곳
        for a, b, pk in _bursts(w, lo, hi, impacts):
            near = _near(t, ms(pk))
            strong = min(float(w[pk]) / 6, 1)
            if kind == "fall":
                still = still_seconds(s, pk, g, w)
                deg = orient_change(s, pk)
                conf = 0.1 * strong + 0.3 * (still / STILL_S) + 0.3 * min(deg / 60, 1)
                conf = 0.8 * conf + 0.1 * near
                reason = (
                    f"충격 없음, 크게 움직임(자이로 {w[pk]:.1f}rad/s), "
                    f"뒤 {still:.1f}초 가만히, 방향 {deg:.0f}° 바뀜"
                )
            else:
                still, deg = 0.0, orient_change(s, pk)
                conf = 0.15 + 0.3 * strong + 0.15 * near
                reason = f"충격 없음, 크게 움직임(자이로 {w[pk]:.1f}rad/s)"
            out.append(make("burst", pk, a, b - 1, pk, still, deg, conf, reason))
    return _rank(out)


def _rank(cs: list[Candidate]) -> list[Candidate]:
    return sorted(cs, key=lambda c: -c.confidence)


# ── 전체 ──
def align(s: Session, kind: str | None = None) -> list[MarkResult]:
    """기록 하나의 이름표마다 후보를 찾고, 같은 일을 두 번 주지 않게 하나씩 고른다."""
    kind = kind or s.kind or "daily"
    targets = plan(s.marks, kind)
    results: list[MarkResult] = []
    for t in targets:
        cs = candidates_for(s, t, kind)
        results.append(
            MarkResult(
                t.label,
                t.mark.t_ms,
                kind,
                int(t.lo_ms),
                int(t.hi_ms),
                int(t.anchor_ms),
                cs[:TOP_N],
            )
        )

    # 확신도 높은 짝부터: 이름표가 아직 없고 그 일을 아무도 안 가져갔으면 준다
    pairs = [
        (c.confidence, r, k)
        for r in range(len(results))
        for k, c in enumerate(results[r].candidates)
    ]
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    used: list[int] = []
    for _, r, k in pairs:
        res = results[r]
        if res.chosen is not None:
            continue
        ev = res.candidates[k].event_ms
        if any(abs(ev - u) < SAME_EVENT_S * 1000 for u in used):
            continue
        res.chosen = k
        used.append(ev)

    for res in results:
        if not res.candidates:
            res.note = "찾는 범위에 후보가 없어요 (움직임이 작거나 기록 밖)"
        elif res.chosen is None:
            res.note = "후보가 모두 다른 이름표에 먼저 갔어요. 직접 확인하세요"
    return results


def series(s: Session, lo_ms: float, hi_ms: float, hz: int = 10) -> dict:
    """그림용: lo~hi 구간의 |a|(g)·|자이로|(rad/s)를 hz로 줄인 값(칸마다 가장 큰 값)"""
    if len(s) == 0:
        return {"t0": int(lo_ms), "dt": int(1000 / hz), "g": [], "w": []}
    g, w = magnitudes(s)
    a, b = s.index_of(lo_ms), s.index_of(hi_ms) + 1
    step = max(1, FS // hz)
    gs, ws = [], []
    for i in range(a, b, step):
        gs.append(round(float(g[i : i + step].max()), 2))
        ws.append(round(float(w[i : i + step].max()), 2))
    return {"t0": int(round(s.time_of(a))), "dt": int(1000 * step / FS), "g": gs, "w": ws}
