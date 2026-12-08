"""워치 낙상 모델 학습·내보내기 (#163): v1 + v2 트리 모델, 순위 평균.

    pip install -r tools/requirements-ml.txt
    python -m tools.fall_model.train_export <trials.pkl> <session.csv> <memo.txt>
        [--out android/gesture/src/main/resources/fall_model.txt]
        [--vectors android/gesture/src/test/resources/fall_model_vectors.txt]

- 후보: |a|가 1.6g를 넘고 앞뒤 1초 중 가장 큰 칸(후보끼리 1초 간격), 50Hz.
- 창: 후보 앞 60칸 ~ 뒤 140칸 (1.2초 + 2.8초). 가속도 g, 자이로 rad/s.
- 양성: 공개 데이터 낙상 시도마다 가장 큰 충격, 우리 녹화의 F(낙상) 1분마다 가장 큰 충격.
- 음성: 공개 데이터 일상 동작 시도의 모든 후보, 우리 녹화 D(일상) 1분의 모든 후보.
- 점수: 두 모델 확률이 떼어 놓고 잰 음성 확률 중 몇 %보다 큰지의 평균(0~1). CUT 이상이면 낙상 같음.

trials.pkl은 공개 낙상 데이터를 모은 것(data/public_fall, Git 밖)이다. 각 항목은
{"ds", "subj", "fall": bool, "fall_span": (시작초, 끝초) 또는 None,
 "acc": [N,3] g, "gyr": [N,3] rad/s}, 50Hz.
우리 녹화(session.csv, memo.txt)는 data/fall_sessions/raw (Git 밖). memo 줄은 "HH:MM F1" 꼴.
특징 계산은 android/gesture/.../FallModel.kt의 FallFeatures와 같아야 한다 (테스트 벡터로 확인).
"""

from __future__ import annotations

import argparse
import datetime as dt
import pickle
from pathlib import Path

import numpy as np

from tools import tree_export

FS, PRE, POST = 50, 60, 140
SESSION_DAY = dt.date(2026, 12, 5)
OURS_W = 10.0  # 우리 워치 녹화를 공개 데이터보다 이만큼 더 믿는다
CUT = 0.97  # 2026-12-07: 우리 녹화를 떼어 놓고 낙상 5/5, 세게 한 일상 충격 6/27
OUT = Path("android/gesture/src/main/resources/fall_model.txt")
VECTORS = Path("android/gesture/src/test/resources/fall_model_vectors.txt")


# ── 후보와 창 (FallModelDetector.kt와 같아야 함) ──
def candidates(acc: np.ndarray) -> list[int]:
    g = np.linalg.norm(acc, axis=1)
    idx: list[int] = []
    for i in range(PRE, len(g) - POST):
        if g[i] > 1.6 and g[i] == g[max(0, i - FS) : i + FS].max():
            if not idx or i - idx[-1] >= FS:
                idx.append(i)
    return idx


def window(acc: np.ndarray, gyr: np.ndarray, i: int) -> np.ndarray:
    return np.concatenate([acc[i - PRE : i + POST], gyr[i - PRE : i + POST]], 1).astype(np.float64)


# ── 특징 (FallModel.kt FallFeatures와 같아야 함) ──
def unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-6)


def v1feats(X: np.ndarray) -> np.ndarray:
    a, w = X[:, :, :3], X[:, :, 3:]
    g = np.linalg.norm(a, axis=2)
    gm = np.linalg.norm(w, axis=2)
    pre, post, late = slice(0, PRE), slice(PRE + 15, None), slice(PRE + 50, None)
    ori_pre = a[:, 0:20].mean(1)
    ori_post = a[:, -40:].mean(1)
    norms = np.linalg.norm(ori_pre, axis=1) * np.linalg.norm(ori_post, axis=1)
    cosang = (ori_pre * ori_post).sum(1) / (norms + 1e-6)
    return np.column_stack(
        [
            g[:, PRE],
            g[:, pre].min(1),
            (g[:, pre] < 0.5).sum(1),
            g[:, pre].std(1),
            gm[:, pre].max(1),
            gm[:, PRE - 10 : PRE + 10].max(1),
            g[:, post].std(1),
            np.abs(g[:, late] - 1).mean(1),
            gm[:, late].mean(1),
            gm[:, late].max(1),
            cosang,
            unit(ori_post),
            unit(ori_pre),
        ]
    )


def v2feats(X: np.ndarray) -> np.ndarray:
    A = X[:, :, :3]
    g = np.linalg.norm(A, axis=2)

    def ang(u, v):
        return np.degrees(np.arccos(np.clip((unit(u) * unit(v)).sum(-1), -1, 1)))

    o_early = A[:, 0:15].mean(1)
    o_late_pre = A[:, PRE - 12 : PRE - 3].mean(1)
    o_post = A[:, -40:].mean(1)
    o_mid = A[:, PRE + 30 : PRE + 60].mean(1)
    after = g[:, PRE + 50 :]
    return np.column_stack(
        [
            ang(o_early, o_late_pre),
            ang(o_early, o_post),
            ang(o_mid, o_post),
            np.abs(g[:, PRE - 25 : PRE + 25] - 1).sum(1) / 50,
            after.std(1),
            np.abs(after - 1).max(1),
            (np.abs(after - 1) < 0.1).mean(1),
            g[:, PRE],
            g[:, :PRE].min(1),
            g[:, :PRE].std(1),
            np.abs(np.diff(g[:, PRE - 10 : PRE + 10], axis=1)).max(1),
        ]
    )


FEATURES = {"v1": v1feats, "v2": v2feats}


# ── 데이터 읽기 ──
def public_windows(trials: list[dict]):
    """공개 데이터 → (창, 라벨, 묶음)"""
    X, y, grp = [], [], []
    for t in trials:
        c = candidates(t["acc"])
        if t["fall"]:
            lo, hi = 0, len(t["acc"])
            if t["fall_span"] is not None:
                s, e = t["fall_span"]
                lo, hi = int((s - 1) * FS), int((e + 2) * FS)
            inside = [i for i in c if lo <= i < hi]
            if not inside:
                continue
            g = np.linalg.norm(t["acc"], axis=1)
            c, labels = [max(inside, key=lambda i: g[i])], [1]
        else:
            labels = [0] * len(c)
        for i, lab in zip(c, labels, strict=True):
            X.append(window(t["acc"], t["gyr"], i))
            y.append(lab)
            grp.append(f"{t['ds']}:{t['subj']}")
    return X, y, grp


def session_grid(path: Path) -> tuple[np.ndarray, np.ndarray, float]:
    """연속 기록(100Hz, m/s²) → 50Hz 칸의 가속도(g)·자이로, 첫 칸 시각(epoch ms)"""
    acc, gyr = [], []
    for line in open(path, encoding="utf-8"):
        if line[0] == "#" or line.startswith("epoch"):
            continue
        p = line.rstrip().split(",")
        if len(p) < 5:
            continue
        if p[1] in ("acc", "gyr"):
            (acc if p[1] == "acc" else gyr).append([int(p[0])] + [float(v) for v in p[2:5]])
    acc_a, gyr_a = np.array(acc), np.array(gyr)
    grid = np.arange(acc_a[0, 0], acc_a[-1, 0], 1000 / FS)
    A = np.column_stack([np.interp(grid, acc_a[:, 0], acc_a[:, k]) for k in (1, 2, 3)]) / 9.81
    G = np.column_stack([np.interp(grid, gyr_a[:, 0], gyr_a[:, k]) for k in (1, 2, 3)])
    return A, G, float(grid[0])


def session_windows(session: Path, memo: Path):
    """우리 녹화 → (창, 라벨, 묶음). F 1분은 가장 큰 충격 하나만 양성, D 1분은 모두 음성"""
    A, G, t0 = session_grid(session)
    g = np.linalg.norm(A, axis=1)
    cands = candidates(A)
    X, y, grp = [], [], []
    for line in open(memo, encoding="utf-8"):
        if not line.strip() or line.startswith("#"):
            continue
        hhmm, aid = line.split()
        h, m = map(int, hhmm.split(":"))
        day = SESSION_DAY
        start = dt.datetime(day.year, day.month, day.day, h, m).timestamp() * 1000
        lo, hi = int((start - t0) / 20), int((start + 60_000 - t0) / 20)
        cs = [i for i in cands if lo <= i < hi]
        if not cs:
            continue
        if aid.startswith("F"):
            cs, labels = [max(cs, key=lambda i: g[i])], [1]
        else:
            labels = [0] * len(cs)
        for i, lab in zip(cs, labels, strict=True):
            X.append(window(A, G, i))
            y.append(lab)
            grp.append(f"OURS:{aid}")
    return X, y, grp


# ── 학습 ──
def gbm():  # pragma: no cover - sklearn이 있는 학습 PC에서만
    from sklearn.ensemble import HistGradientBoostingClassifier

    return HistGradientBoostingClassifier(
        max_iter=200,
        learning_rate=0.05,
        max_leaf_nodes=15,
        class_weight="balanced",
        random_state=0,
    )


def synthetic_windows(rng: np.random.Generator) -> list[np.ndarray]:
    """Kotlin 일치 시험용 가짜 창 4개 (실제 센서 값 아님): 짝수는 낙상 비슷, 홀수는 일상 비슷"""
    out = []
    n = PRE + POST
    for k in range(4):
        a = np.tile([0.0, 0.0, 1.0], (n, 1)) + rng.normal(0, 0.05, (n, 3))
        w = rng.normal(0, 0.1, (n, 3))
        if k % 2 == 0:  # 충격 뒤 손목이 돌아간 채 가만히
            a[PRE - 8 : PRE] *= 0.3
            a[PRE] = [1.5, 2.5, 3.0 + k]
            a[PRE + 20 :] = np.array([0.95, 0.1, 0.2]) + rng.normal(0, 0.01, (n - PRE - 20, 3))
            w[PRE - 10 : PRE + 10] += rng.normal(0, 4, (20, 3))
            w[PRE + 20 :] = rng.normal(0, 0.02, (n - PRE - 20, 3))
        else:  # 툭 치고 손목 방향 그대로, 계속 움직임
            a[PRE] = [0.3, 0.4, 2.2]
            a += rng.normal(0, 0.2, (n, 3))
            w += rng.normal(0, 1.0, (n, 3))
        out.append(np.concatenate([a, w], 1))
    return out


def train(trials: Path, session: Path, memo: Path, out: Path, vectors: Path):  # pragma: no cover
    from sklearn.model_selection import GroupKFold

    X, y, grp = public_windows(pickle.load(open(trials, "rb")))
    Xo, yo, go = session_windows(session, memo)
    ours = np.array([False] * len(X) + [True] * len(Xo))
    X, y, grp = np.stack(X + Xo), np.array(y + yo), np.array(grp + go)
    weight = np.where(ours, OURS_W, 1.0)
    print(f"후보 {len(y)}개 (낙상 {y.sum()}), 우리 녹화 {ours.sum()}개 (낙상 {y[ours].sum()})")
    F = {name: f(X) for name, f in FEATURES.items()}

    # 떼어 놓고 잰 확률 (묶음 = 사람 / 우리 녹화 1분)
    refs, ranks = {}, {}
    for name, M in F.items():
        o = np.zeros(len(y))
        for tr, va in GroupKFold(5).split(M, y, grp):
            model = gbm().fit(M[tr], y[tr], sample_weight=weight[tr])
            o[va] = model.predict_proba(M[va])[:, 1]
        refs[name] = tree_export.quantile_ref(o[y == 0])
        ranks[name] = tree_export.rank(refs[name], o)
    score = (ranks["v1"] + ranks["v2"]) / 2
    print("\n떼어 놓고 잰 성적:\n 기준   전체 낙상  전체 일상 | 우리 낙상  우리 일상")
    for cut in (0.90, 0.93, 0.95, 0.97, 0.98, 0.99):
        f = score >= cut
        po, ne = ours & (y == 1), ours & (y == 0)
        print(
            f" {cut:.2f}  {f[y == 1].mean():9.2f}  {f[y == 0].mean():9.3f} | "
            f"{f[po].sum()}/{po.sum():<7} {f[ne].sum()}/{ne.sum()}"
        )

    final = {name: gbm().fit(M, y, sample_weight=weight) for name, M in F.items()}
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("# WatchOut 낙상 모델 (#163): v1+v2 트리 모델, 순위 평균. ")
        f.write("tools/fall_model/train_export.py\n")
        f.write(f"fallmodel 1 fs {FS} pre {PRE} post {POST} cut {CUT}\n")
        for name, m in final.items():
            baseline, trees = tree_export.sklearn_parts(m)
            tree_export.write_model(f, name, F[name].shape[1], baseline, trees, refs[name])

    with open(vectors, "w", encoding="utf-8", newline="\n") as f:
        f.write("# 가짜 창: 200줄 ax ay az gx gy gz (g, rad/s), 그다음 expect p1 p2 score\n")
        for W in synthetic_windows(np.random.default_rng(7)):
            p = {n: final[n].predict_proba(FEATURES[n](W[None]))[0, 1] for n in FEATURES}
            s = (tree_export.rank(refs["v1"], p["v1"]) + tree_export.rank(refs["v2"], p["v2"])) / 2
            f.write("window\n")
            f.write("\n".join(" ".join(f"{v:.9g}" for v in row) for row in W) + "\n")
            f.write(f"expect {p['v1']:.9g} {p['v2']:.9g} {s:.9g}\n")
    print(f"\n{out}, {vectors} 저장")


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("trials", type=Path)
    ap.add_argument("session", type=Path)
    ap.add_argument("memo", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--vectors", type=Path, default=VECTORS)
    a = ap.parse_args(argv)
    train(a.trials, a.session, a.memo, a.out, a.vectors)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
