"""수집 기록 읽기 테스트 (#236). 가짜 센서 값만 쓴다."""

import numpy as np

from tools.collect.session import FS, parse_lines, read_session
from tools.collect.tests.fake import Rec


def test_info_marks_and_grid():
    r = Rec(10)
    r.mark(3.0, "앞으로 넘어짐")
    r.mark(1.0, "fall_demo")
    s = parse_lines(r.lines(kind="fall", hand="RIGHT"))
    assert s.kind == "fall" and s.hand == "RIGHT"
    assert s.info["imu_period_us"] == "10000"
    assert [m.text for m in s.marks] == ["fall_demo", "앞으로 넘어짐"]  # 시각 순서
    assert s.marks[1].t_ms == r.ms(3.0)
    assert abs(len(s) - 10 * FS) <= 1
    g = np.linalg.norm(s.acc, axis=1)
    assert abs(g.mean() - 1.0) < 0.02  # m/s² → g
    assert s.index_of(s.time_of(100)) == 100


def test_mark_text_keeps_korean_and_ppg_and_broken_lines_skipped(tmp_path):
    r = Rec(3)
    r.mark(1.5, "의자에서 미끄러짐 (천천히)")
    lines = ["﻿" + r.lines()[0]] + r.lines()[1:] + ["1796000009999,acc,0.1"]  # 잘린 끝 줄
    p = tmp_path / "collect__daily__20261210-141530.csv"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    s = read_session(p)
    assert s.kind == "daily"
    assert s.marks[0].text == "의자에서 미끄러짐 (천천히)"
    assert s.acc.shape[1] == 3 and s.gyr.shape == s.acc.shape


def test_no_sensor_lines_gives_empty_session():
    s = parse_lines(["# watchout session v1,kind=gesture", "1796000000000,mark,부르기"])
    assert len(s) == 0 and s.marks[0].text == "부르기"


def test_missing_gyro_is_zero():
    lines = [f"{1796000000000 + k * 10},acc,0,0,9.81" for k in range(100)]
    s = parse_lines(lines)
    assert len(s) > 0 and not s.gyr.any()
