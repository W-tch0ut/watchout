"""train_gate 테스트 (#44). 작은 가짜 특징 표만 쓴다 (실제 녹화 없음)."""

import numpy as np
import pytest

from tools.gesture_gate import train_gate as tg


def _write_table(path, rows, hours=1.0):
    lines = ["label,group,file,start_ms,f0,f1"]
    lines += [",".join(str(v) for v in r) for r in rows]
    lines.append(f"# hours {hours:.4f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_read_table(tmp_path):
    p = tmp_path / "t.csv"
    _write_table(
        p,
        [
            (1, "push@20261207", "push__20261207-1.csv", 0, 1.5, 2),
            (0, "session__a.csv", "session__a.csv", 1000, 0.1, -3),
        ],
        hours=0.25,
    )
    t = tg.read_table(p)
    assert t.labels.tolist() == [1, 0]
    assert t.names == ["f0", "f1"]
    assert t.features.tolist() == [[1.5, 2.0], [0.1, -3.0]]
    assert t.hours == 0.25
    assert t.from_session.tolist() == [False, True]


def test_read_empty_table(tmp_path):
    p = tmp_path / "t.csv"
    _write_table(p, [], hours=0)
    t = tg.read_table(p)
    assert len(t.labels) == 0 and t.features.shape == (0, 2)


def test_cut_keeps_requested_share_of_gestures():
    ranks = np.linspace(0, 1, 101)
    cut = tg.cut_for_keep(ranks, 0.95)
    assert (ranks >= cut).mean() == pytest.approx(0.95, abs=0.011)


def test_report_counts_daily_passes_per_hour():
    t = tg.Table(
        labels=np.array([1, 1, 1, 1, 0, 0, 0, 0]),
        groups=np.array(["g"] * 4 + ["s"] * 3 + ["idle@1"]),
        files=np.array(["push"] * 4 + ["session__s.csv"] * 3 + ["idle__1.csv"]),
        features=np.zeros((8, 2)),
        names=["f0", "f1"],
        hours=0.5,
    )
    ranks = np.array([0.9, 0.95, 0.99, 1.0, 0.1, 0.97, 0.2, 0.99])
    (r,) = tg.report_rows(t, ranks, keeps=(1.0,))
    assert r["cut"] == pytest.approx(0.9)
    assert r["gestures_kept"] == 1.0
    assert r["daily_passed"] == 0.5  # 0.97과 0.99
    assert r["daily_per_hour"] == 2.0  # 연속 기록에서 통과한 것만(0.97 하나) / 0.5시간


def test_warnings_when_data_is_thin():
    t = tg.Table(
        labels=np.array([1, 0]),
        groups=np.array(["push@1", "session__a.csv"]),
        files=np.array(["push__1.csv", "session__a.csv"]),
        features=np.zeros((2, 1)),
        names=["f0"],
        hours=0.1,
    )
    w = tg.warnings_for(t)
    assert any("제스처 구간이 1개뿐" in x for x in w)
    assert any("0.10시간뿐" in x for x in w)
    assert sum("떼어 놓고 잴 수 없다" in x for x in w) == 2


def test_main_stops_before_training_when_groups_missing(tmp_path, capsys):
    p = tmp_path / "t.csv"
    rows = [(1, "push@1", "push__1.csv", 0, 1, 1), (0, "session__a.csv", "session__a.csv", 0, 0, 0)]
    _write_table(p, rows)
    assert tg.main([str(p), "--out", str(tmp_path / "gate.txt")]) == 1
    assert not (tmp_path / "gate.txt").exists()
    assert "떼어 놓고 잴 수 없다" in capsys.readouterr().out
