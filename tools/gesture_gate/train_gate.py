"""제스처 문지기 학습 (#44): 특징 표 → 성적 보고 → 워치용 모델 파일.

특징 표는 워치 코드로 만든다(특징 계산이 워치와 똑같다):
    cd android; .\\gradlew :gesture:gateData
        -Pin=data/gesture_gate/raw -Pout=data/gesture_gate/gate_table.csv
학습 (sklearn 필요: pip install -r tools/requirements-ml.txt):
    python -m tools.gesture_gate.train_gate data/gesture_gate/gate_table.csv
        [--out android/gesture/src/main/resources/gesture_gate.txt] [--keep 0.95]

성적은 묶음(제스처 녹화는 날·제스처, 연속 기록은 파일)별로 떼어 놓고 잰다
(학습 때 본 묶음으로 시험하지 않음).
기준(cut)은 "떼어 놓고 잰 제스처 중 keep만큼 통과"하는 값으로 정한다.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tools import tree_export

DEFAULT_OUT = Path("android/gesture/src/main/resources/gesture_gate.txt")
KEEPS = (0.90, 0.95, 0.98)

# 이보다 적으면 성적을 믿을 수 없다고 알린다
MIN_GESTURES = 60
MIN_HOURS = 0.5


@dataclass
class Table:
    labels: np.ndarray  # 1 = 제스처, 0 = 평소 움직임
    groups: np.ndarray
    files: np.ndarray
    features: np.ndarray
    names: list[str]
    hours: float  # 연속 기록 시간

    @property
    def from_session(self) -> np.ndarray:
        """연속 기록에서 나온 줄 (1시간에 몇 번 잘못 통과하나는 이것으로만 센다)"""
        return np.array([f.startswith("session__") for f in self.files], dtype=bool)


def read_table(path: Path) -> Table:
    """GateDataDump가 만든 표를 읽는다"""
    hours = 0.0
    rows: list[list[str]] = []
    with open(path, encoding="utf-8") as f:
        lines = [line for line in f if line.strip()]
    for line in lines:
        if line.startswith("# hours"):
            hours = float(line.split()[2])
    data = [line for line in lines if not line.startswith("#")]
    reader = csv.reader(data)
    header = next(reader)
    rows = list(reader)
    names = header[4:]
    if not rows:
        empty = np.zeros(0, str)
        return Table(np.zeros(0, int), empty, empty, np.zeros((0, len(names))), names, hours)
    return Table(
        labels=np.array([int(r[0]) for r in rows]),
        groups=np.array([r[1] for r in rows]),
        files=np.array([r[2] for r in rows]),
        features=np.array([[float(v) for v in r[4:]] for r in rows]),
        names=names,
        hours=hours,
    )


def cut_for_keep(pos_ranks: np.ndarray, keep: float) -> float:
    """제스처 순위 중 keep만큼이 넘는 기준값 (예: keep 0.95 → 하위 5% 값)"""
    return float(np.quantile(pos_ranks, 1 - keep))


def report_rows(t: Table, ranks: np.ndarray, keeps=KEEPS) -> list[dict]:
    """keep마다 기준값, 실제 통과한 제스처, 통과한 평소 움직임(전체·1시간당)"""
    pos, neg = t.labels == 1, t.labels == 0
    sess = t.from_session & neg
    out = []
    for keep in keeps:
        cut = cut_for_keep(ranks[pos], keep)
        passed = ranks >= cut
        out.append(
            {
                "keep": keep,
                "cut": cut,
                "gestures_kept": float(passed[pos].mean()),
                "daily_passed": float(passed[neg].mean()) if neg.any() else float("nan"),
                "daily_per_hour": (
                    float(passed[sess].sum() / t.hours) if t.hours > 0 else float("nan")
                ),
            }
        )
    return out


def warnings_for(t: Table) -> list[str]:
    """데이터가 모자라면 무엇이 모자란지"""
    out = []
    n_pos = int((t.labels == 1).sum())
    if n_pos < MIN_GESTURES:
        out.append(f"제스처 구간이 {n_pos}개뿐 (권장 {MIN_GESTURES}개 이상, 제스처마다 20번)")
    if t.hours < MIN_HOURS:
        out.append(f"연속 기록이 {t.hours:.2f}시간뿐 (권장 {MIN_HOURS}시간 이상, 제스처 없이)")
    for lab, what in ((1, "제스처"), (0, "평소 움직임")):
        if len(set(t.groups[t.labels == lab])) < 2:
            out.append(f"{what} 묶음이 2개보다 적어 떼어 놓고 잴 수 없다 (다른 날·파일로 더)")
    return out


# sklearn이 있는 학습 PC에서만 돈다 (CI에는 sklearn이 없다)
def train(t: Table, keep: float, out_path: Path) -> None:  # pragma: no cover
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupKFold

    def gbm():
        return HistGradientBoostingClassifier(
            max_iter=150,
            learning_rate=0.05,
            max_leaf_nodes=15,
            class_weight="balanced",
            random_state=0,
        )

    n_groups = len(set(t.groups))
    oof = np.zeros(len(t.labels))
    for tr, va in GroupKFold(min(5, n_groups)).split(t.features, t.labels, t.groups):
        oof[va] = gbm().fit(t.features[tr], t.labels[tr]).predict_proba(t.features[va])[:, 1]
    ref = tree_export.quantile_ref(oof[t.labels == 0])
    ranks = tree_export.rank(ref, oof)

    print("\n떼어 놓고 잰 성적 (묶음 단위):")
    print(" 제스처 남기기  기준   남은 제스처  통과한 평소 움직임  1시간에")
    for r in report_rows(t, ranks):
        print(
            f"   {r['keep']:.0%}       {r['cut']:.3f}   {r['gestures_kept']:6.0%}"
            f"        {r['daily_passed']:6.1%}          {r['daily_per_hour']:5.1f}번"
        )

    cut = cut_for_keep(ranks[t.labels == 1], keep)
    final = gbm().fit(t.features, t.labels)
    baseline, trees = tree_export.sklearn_parts(final)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as out:
        out.write("# WatchOut 제스처 문지기 (#44). tools/gesture_gate/train_gate.py가 만듦\n")
        out.write(f"gesturegate 1 cut {cut:.6g} keep {keep}\n")
        tree_export.write_model(out, "gate", t.features.shape[1], baseline, trees, ref)
    print(f"\n제스처 {keep:.0%}를 남기는 기준 {cut:.3f}로 {out_path} 저장")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("table", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--keep", type=float, default=0.95, help="통과시킬 제스처 비율 (기준값을 정함)")
    args = ap.parse_args(argv)
    t = read_table(args.table)
    n_pos, n_neg = int((t.labels == 1).sum()), int((t.labels == 0).sum())
    print(f"제스처 {n_pos}개, 평소 움직임 {n_neg}개, 연속 기록 {t.hours:.2f}시간")
    problems = warnings_for(t)
    for w in problems:
        print("⚠", w)
    if any("떼어 놓고 잴 수 없다" in w for w in problems):
        return 1
    train(t, args.keep, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
