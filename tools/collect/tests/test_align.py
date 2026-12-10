"""이름표 → 실제로 일어난 때 맞추기 테스트 (#236). 가짜 센서 값만 쓴다."""

import re

import numpy as np

from tools.collect import align as al
from tools.collect.session import Mark, parse_lines
from tools.collect.tests.fake import Rec


def _session(r: Rec, kind: str):
    return parse_lines(r.lines(kind=kind))


def _at(r: Rec, ms: int) -> float:
    return (ms - r.t0) / 1000


def test_fall_picks_real_fall_among_daily_impacts_before_mark():
    r = Rec(100)
    r.hit(40, g=2.6)  # 일상 충격 (더 멂)
    r.fall(60, g=3.1)  # 진짜 낙상
    r.hit(66, g=2.8)  # 낙상보다 크고 표시와 가까운 일상 충격 (누운 채)
    r.hit(85, g=2.4)
    r.mark(80, "앞으로 넘어짐")
    s = _session(r, "fall")
    [res] = al.align(s)
    assert res.kind == "fall" and res.label == "앞으로 넘어짐"
    best = res.candidates[res.chosen]
    assert abs(_at(r, best.event_ms) - 60) < 0.1
    assert best.offset_s < -19
    assert "충격 3.1g" in best.reason and "가만히" in best.reason and "방향" in best.reason
    assert best.reason.startswith("표시 20.0초 전")
    assert len(res.candidates) >= 3  # 40·66·85(표시 뒤 2초 넘음 → 빠짐)·60
    assert all(_at(r, c.event_ms) < 82.1 for c in res.candidates)
    assert re.fullmatch(r"\d\d:\d\d:\d\d\.\d", best.time_str)


def test_stillness_and_orientation_scores():
    r = Rec(30)
    r.fall(10, turn_deg=70)
    r.hit(22)
    s = _session(r, "fall")
    g, w = al.magnitudes(s)
    i_fall, i_hit = s.index_of(r.ms(10)), s.index_of(r.ms(22))
    assert al.still_seconds(s, i_fall, g, w) >= 2.4
    assert al.still_seconds(s, i_hit, g, w) < 1.0
    assert 60 < al.orient_change(s, i_fall) < 80
    assert al.orient_change(s, i_hit) < 10
    assert al.orient_change(s, 5) == 0.0  # 앞이 기록 밖


def test_fall_demo_searches_after_button_and_is_merged_with_label():
    r = Rec(90)
    r.fall(20, g=3.5)  # 버튼 앞의 낙상 비슷한 것 (다른 시연)
    r.mark(30, "fall_demo")
    r.fall(38, g=2.5)
    r.mark(55, "뒤로 넘어짐")
    s = _session(r, "fall")
    [res] = al.align(s)  # fall_demo는 따로 줄을 만들지 않는다
    assert res.label == "뒤로 넘어짐"
    assert abs(_at(r, res.anchor_ms) - 30) < 0.01
    assert _at(r, res.lo_ms) >= 26.9 and _at(r, res.hi_ms) <= 50.1
    best = res.candidates[res.chosen]
    assert abs(_at(r, best.event_ms) - 38) < 0.1
    assert best.reason.startswith("넘어짐 버튼 8.0초 뒤")


def test_lone_fall_demo_gets_own_row():
    r = Rec(60)
    r.mark(10, "fall_demo")
    r.fall(18)
    [res] = al.align(_session(r, "fall"))
    assert res.label == "fall_demo"
    assert abs(_at(r, res.candidates[res.chosen].event_ms) - 18) < 0.1


def test_same_event_not_given_twice():
    r = Rec(80)
    r.mark(30, "fall_demo")
    r.mark(32, "fall_demo")  # 두 버튼 범위가 둘 다 40·47을 본다
    r.fall(40, g=3.5)
    r.fall(47, g=2.0, turn_deg=40)
    a, b = al.align(_session(r, "fall"))
    ea = a.candidates[a.chosen].event_ms
    eb = b.candidates[b.chosen].event_ms
    assert {round(_at(r, ea)), round(_at(r, eb))} == {40, 47}


def test_no_candidate_says_so():
    r = Rec(40)
    r.mark(30, "박수")
    [res] = al.align(_session(r, "daily"))
    assert res.candidates == [] and res.chosen is None and "후보가 없어요" in res.note


def test_daily_prefers_impact_and_uses_burst_when_no_impact():
    r = Rec(60)
    r.hit(10, g=2.5)
    r.mark(13, "책상 치기")
    r.swing(30, amp=4.0)
    r.mark(34, "팔 휘두르기")
    a, b = al.align(_session(r, "daily"))
    ca = a.candidates[a.chosen]
    assert ca.source == "impact" and abs(_at(r, ca.event_ms) - 10) < 0.1
    cb = b.candidates[b.chosen]
    assert cb.source == "burst" and "충격 없음" in cb.reason
    assert 30 < _at(r, cb.event_ms) < 31.5
    # 두 번째 이름표는 첫 이름표(13초) 앞을 보지 않는다
    assert _at(r, b.lo_ms) >= 12.4


def test_gesture_segments_start_and_end():
    r = Rec(40)
    r.wave(5, dur=1.0)
    r.wave(9, dur=0.8)
    r.wave(11, dur=0.06, amp=6)  # 너무 짧음
    r.wave(20, dur=6.0)  # 너무 긺
    r.mark(12, "부르기")
    [res] = al.align(_session(r, "gesture"))
    starts = sorted(round(_at(r, c.start_ms), 1) for c in res.candidates)
    assert len(starts) == 2 and abs(starts[0] - 5) < 0.3 and abs(starts[1] - 9) < 0.3
    best = res.candidates[res.chosen]
    assert abs(_at(r, best.start_ms) - 9) < 0.3 and abs(_at(r, best.end_ms) - 9.8) < 0.3
    assert best.event_ms == best.start_ms
    assert "움직임" in best.reason


def test_segments_merge_small_gaps():
    m = np.array([0, 1, 1, 0, 1, 1, 0, 0, 0, 1], bool)
    assert al.segments(m, gap=1) == [(1, 6), (9, 10)]
    assert al.segments(m) == [(1, 3), (4, 6), (9, 10)]


def test_plan_clips_to_previous_mark():
    ts = [Mark(100_000, "a"), Mark(110_000, "b")]
    t = al.plan(ts, "daily")
    assert t[0].lo_ms == 70_000 and t[1].lo_ms == 99_500 and t[1].hi_ms == 112_000


def test_series_for_plot():
    r = Rec(20)
    r.hit(5, g=3.0)
    s = _session(r, "daily")
    p = al.series(s, r.ms(2), r.ms(8))
    assert p["dt"] == 100 and abs(len(p["g"]) - 61) <= 1
    assert max(p["g"]) >= 2.9
    d = al.align(s)
    assert d == []  # 이름표가 없으면 줄도 없다
