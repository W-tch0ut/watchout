"""낙상 실험 진행기·자르기 테스트. 센서 원본 파일 없이 작은 가짜 값만 쓴다."""

from datetime import date, datetime
from pathlib import Path

import pytest

from tools.fall_session import (
    PROTOCOL,
    Activity,
    Trial,
    cut_all,
    cut_trial,
    label_row,
    memo_labels,
    read_hand,
    read_labels,
    resample,
    run_session,
    select,
)


class FakeClock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def sleep(self, s: float) -> None:
        self.t += s * 1000

    def now_ms(self) -> int:
        return int(self.t)


def _run(acts, prep_s=4.0, rest_s=8.0):
    clock = FakeClock()
    said: list[str] = []
    beeps: list[bool] = []
    seen: list[Trial] = []
    trials = run_session(
        acts, said.append, beeps.append, clock.sleep, clock.now_ms, seen.append, prep_s, rest_s
    )
    return trials, said, beeps, seen, clock


def test_진행기는_시도마다_지금_시각을_기록한다():
    fall = Activity("F1", "앞으로", "fall", "엎어져요", action_s=4, still_s=15, reps=2)
    trials, said, beeps, seen, _ = _run([fall])
    assert [t.rep for t in trials] == [1, 2]
    assert seen == trials  # 시도마다 바로 알려서 중간에 멈춰도 남는다
    # 짧은 삐 3번 + 긴 삐 1번이 시도마다
    assert beeps == [False, False, False, True] * 2
    # 안내 → 쉬기(8) → 준비(4) → 삐 3초 → 지금.
    # 다음 시도는 동작 4 + 가만히 15 + 쉬기 8 + 준비 4 + 삐 3 뒤
    assert trials[0].go_ms == 1_000_000 + (8 + 4 + 3) * 1000
    assert trials[1].go_ms - trials[0].go_ms == (4 + 15 + 8 + 4 + 3) * 1000
    assert any("가만히" in s for s in said)
    assert said[-1].startswith("실험이 모두 끝났어요")


def test_일상_동작은_가만히_안내가_없다():
    adl = Activity("D1", "책상", "adl", "쳐요", reps=1)
    _, said, _, _, _ = _run([adl])
    assert not any("가만히" in s for s in said)


def test_동작_고르기와_횟수_바꾸기():
    acts = select(PROTOCOL, ["F1", "D8"], reps=2)
    assert [a.id for a in acts] == ["F1", "D8"]
    assert acts[0].reps == 2
    assert acts[1].reps == 1  # 타자처럼 한 번만 하는 동작은 그대로
    with pytest.raises(ValueError):
        select(PROTOCOL, ["F9"], None)


def test_프로토콜_낙상은_모두_누워서_가만히가_있다():
    falls = [a for a in PROTOCOL if a.kind == "fall"]
    assert falls and all(a.still_s >= 15 for a in falls)
    assert len({a.id for a in PROTOCOL}) == len(PROTOCOL)


def test_직선으로_이어_50Hz_값을_만든다():
    samples = [(0, (0.0, 10.0)), (100, (10.0, 20.0))]
    assert resample(samples, [0, 20, 50, 100]) == [
        (0.0, 10.0),
        (2.0, 12.0),
        (5.0, 15.0),
        (10.0, 20.0),
    ]


def test_기록이_크게_비면_None():
    samples = [(0, (0.0,)), (500, (1.0,))]
    assert resample(samples, [250]) is None
    assert resample([(1000, (0.0,))], [0]) is None
    assert resample([], [0]) is None


def _session(start: int, end: int, step: int = 10) -> dict:
    acc = [(t, (0.0, 0.0, 9.81)) for t in range(start, end + 1, step)]
    gyr = [(t, (0.1, 0.2, 0.3)) for t in range(start, end + 1, step)]
    return {"acc": acc, "gyr": gyr}


def _label(go: int, action_ms: int = 4000, still_ms: int = 0) -> dict:
    return {
        "trial": "1",
        "activity": "F1",
        "name": "앞으로",
        "kind": "fall",
        "rep": "1",
        "go_epoch_ms": str(go),
        "action_ms": str(action_ms),
        "still_ms": str(still_ms),
    }


def test_시도_하나를_지금_3초_전부터_자른다():
    go = 100_000
    rows = cut_trial(_session(go - 5000, go + 30000), _label(go, 4000, 15000))
    assert rows is not None
    assert rows[0][0] == 0 and rows[1][0] == 20
    # 3초 앞 + 동작 4 + 가만히 15 + 여유 3 = 25초 → 50Hz로 1251개
    assert len(rows) == 1251
    assert rows[0][1] == (0.0, 0.0, 9.81, 0.1, 0.2, 0.3)


def test_워치_기록이_시도를_다_덮지_못하면_건너뛴다():
    go = 100_000
    assert cut_trial(_session(go - 1000, go + 30000), _label(go)) is None


def test_세션_파일의_손_정보를_읽는다():
    assert read_hand(["# hand=RIGHT,imu_period_us=5000", "epoch_ms,sensor,values..."]) == "RIGHT"
    assert read_hand(["epoch_ms,sensor,values..."]) == "?"


def test_자르기_전체_흐름(tmp_path: Path):
    go = 100_000
    lines = ["# hand=LEFT", "epoch_ms,sensor,values..."]
    for t in range(go - 4000, go + 12000, 10):
        lines.append(f"{t},acc,0,0,9.81")
        lines.append(f"{t},gyr,0,0,0")
    session = tmp_path / "session__x.csv"
    session.write_text("\n".join(lines), encoding="utf-8")

    labels = tmp_path / "labels.csv"
    good = label_row(Trial(1, Activity("D1", "책상", "adl", "쳐요"), 1, go))
    late = label_row(Trial(2, Activity("D1", "책상", "adl", "쳐요"), 2, go + 60_000))
    labels.write_text(
        "trial,activity,name,kind,rep,go_epoch_ms,action_ms,still_ms\n"
        + "\n".join(",".join(str(r[k]) for k in r) for r in (good, late)),
        encoding="utf-8",
    )
    assert [r["activity"] for r in read_labels(labels)] == ["D1", "D1"]

    saved, skipped = cut_all(session, tmp_path / "out", labels_path=labels)
    assert saved == 1
    assert skipped == ["D1_02__t002"]
    text = (tmp_path / "out" / "D1_01__t001.csv").read_text(encoding="utf-8").splitlines()
    assert text[0].startswith("# label=D1,kind=adl,rep=1,hand=LEFT,rate_hz=50,go_ms=3000")
    assert text[1] == "timestamp_ms,ax,ay,az,gx,gy,gz"


def test_폰_메모를_이름표로_바꾼다():
    memo = ["# 집에서", "21:05:30 F1", "", "21:06 f1  ", "21:07:10 D1 # 세게"]
    labels = memo_labels(memo, date(2026, 12, 4))
    assert [(r["activity"], r["rep"], r["trial"]) for r in labels] == [
        ("F1", "1", "1"),
        ("F1", "2", "2"),
        ("D1", "1", "3"),
    ]
    go = datetime.fromtimestamp(int(labels[0]["go_epoch_ms"]) / 1000)
    assert (go.hour, go.minute, go.second) == (21, 5, 30)
    assert labels[0]["still_ms"] == "15000"
    assert labels[2]["kind"] == "adl"


def test_메모가_자정을_넘으면_다음_날로_본다():
    labels = memo_labels(["23:59:50 D2", "00:00:20 D2"], date(2026, 12, 4))
    first, second = (int(r["go_epoch_ms"]) for r in labels)
    assert second - first == 30_000


def test_메모의_모르는_동작은_알려_준다():
    with pytest.raises(ValueError):
        memo_labels(["21:00:00 X9"], date(2026, 12, 4))


def test_메모로_자를_때는_앞뒤를_넓게_자른다(tmp_path: Path):
    go = int(datetime(2026, 12, 4, 21, 0, 0).timestamp() * 1000)
    lines = ["# hand=RIGHT", "epoch_ms,sensor,values..."]
    for t in range(go - 20_000, go + 30_000, 10):
        lines.append(f"{t},acc,0,0,9.81")
        lines.append(f"{t},gyr,0,0,0")
    session = tmp_path / "session__x.csv"
    session.write_text("\n".join(lines), encoding="utf-8")
    memo = tmp_path / "memo.txt"
    memo.write_text("21:00:00 D1\n", encoding="utf-8")
    saved, skipped = cut_all(session, tmp_path / "out", memo_path=memo)
    assert (saved, skipped) == (1, [])
    text = (tmp_path / "out" / "D1_01__t001.csv").read_text(encoding="utf-8").splitlines()
    assert "hand=RIGHT" in text[0] and "go_ms=11000" in text[0]
    # 앞 11초 + 동작 4초 + 뒤 11초 = 26초 → 50Hz 1301개 + 헤더 2줄
    assert len(text) == 1301 + 2
