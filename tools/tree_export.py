"""sklearn HistGradientBoosting 모델을 워치가 읽는 글자 형식으로 쓰기 (#163 낙상, #44 문지기).

워치 쪽은 android/gesture/.../GradientTrees.kt가 읽는다. 형식:

    model <이름> <특징 수> <baseline> <트리 수>
    tree <마디 수>
    <잎 0/1> <특징> <기준값> <빈값 왼쪽 0/1> <왼쪽> <오른쪽> <값>    (마디 수만큼)
    ref <이름> <개수> <음성 예시 확률 분위값...>

순위(rank)는 "음성 예시(일상 동작) 확률 중 몇 %보다 큰가"(0~1)이고,
워치와 같게 분위표에 선형 보간한다.
이 파일은 numpy만 쓴다. sklearn 모델에서 값을 꺼내는 [sklearn_parts]만 sklearn 모델을 받는다.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TextIO

import numpy as np

# 순위표 칸 수 (0%, 0.25%, ..., 100%)
REF_POINTS = 401


def tree_rows(nodes: np.ndarray) -> list[str]:
    """트리 하나의 마디들(sklearn predictor.nodes 구조 배열) → 글자 줄들"""
    return [
        f"{int(n['is_leaf'])} {int(n['feature_idx'])} {float(n['num_threshold']):.9g} "
        f"{int(n['missing_go_to_left'])} {int(n['left'])} {int(n['right'])} {float(n['value']):.9g}"
        for n in nodes
    ]


def quantile_ref(neg_probs: np.ndarray, points: int = REF_POINTS) -> np.ndarray:
    """음성 예시 확률 → 순위표 (0~100% 분위값)"""
    return np.quantile(np.asarray(neg_probs, dtype=float), np.linspace(0, 1, points))


def rank(ref: np.ndarray, p: np.ndarray | float) -> np.ndarray:
    """순위표에서 p의 자리(0~1). GradientTrees.rank()와 같다"""
    q = np.linspace(0, 1, len(ref))
    return np.interp(p, ref, q, left=0.0, right=1.0)


def write_model(
    out: TextIO,
    name: str,
    n_features: int,
    baseline: float,
    trees: list[np.ndarray],
    ref: np.ndarray,
) -> None:
    """모델 하나(`model` 줄부터 `ref` 줄까지)를 쓴다"""
    out.write(f"model {name} {n_features} {baseline:.9g} {len(trees)}\n")
    for nodes in trees:
        rows = tree_rows(nodes)
        out.write(f"tree {len(rows)}\n")
        out.write("\n".join(rows) + "\n")
    out.write(f"ref {name} {len(ref)} " + " ".join(f"{v:.6g}" for v in ref) + "\n")


def sklearn_parts(model) -> tuple[float, list[np.ndarray]]:
    """학습한 HistGradientBoostingClassifier(두 갈래) → (baseline, 트리마다 마디 배열)

    sklearn의 공개되지 않은 속성(`_baseline_prediction`, `_predictors`)을 읽는다.
    그래서 sklearn 버전을 고정한다(tools/requirements-ml.txt). 버전을 올리는 PR에서는 모델을
    다시 내보내고, 같은 계산 확인(`test_fall_model_file.py`, Kotlin `FallModelTest`)이
    통과하는지 꼭 본다 (#214).
    """
    baseline = float(np.ravel(model._baseline_prediction)[0])
    return baseline, [pred.nodes for (pred,) in model._predictors]


# ── 읽기 (워치 GradientTrees.kt와 같은 계산, 내보낸 파일 확인용 #214) ─────────────


@dataclass(frozen=True)
class Trees:
    """글자 파일에서 읽은 모델 하나. [proba]·[rank]는 GradientTrees.kt와 같다"""

    name: str
    n_features: int
    baseline: float
    trees: list[np.ndarray]  # 마디마다 (잎, 특징, 기준값, 빈값 왼쪽, 왼쪽, 오른쪽, 값)
    ref: np.ndarray

    def proba(self, x: np.ndarray) -> float:
        if len(x) != self.n_features:
            raise ValueError(f"특징 {len(x)}개, 모델은 {self.n_features}개")
        raw = self.baseline
        for nodes in self.trees:
            i = 0
            while nodes[i, 0] == 0:
                v = x[int(nodes[i, 1])]
                go_left = bool(nodes[i, 3]) if np.isnan(v) else v <= nodes[i, 2]
                i = int(nodes[i, 4] if go_left else nodes[i, 5])
            raw += nodes[i, 6]
        return float(1.0 / (1.0 + np.exp(-raw)))

    def rank(self, p: float) -> float:
        return float(rank(self.ref, p))


def content_lines(text: str) -> Iterator[str]:
    """빈 줄과 `#` 줄을 뺀 줄들 (GradientTrees.contentLines와 같다)"""
    return (s for s in (line.rstrip() for line in text.splitlines()) if s and not s.startswith("#"))


def read_model(lines: Iterator[str]) -> Trees:
    """`model` 줄부터 `ref` 줄까지 하나를 읽는다 ([write_model]의 반대)"""
    m = next(lines).split(" ")
    if m[0] != "model":
        raise ValueError(f"model 줄이 아니다: {m[0]}")
    trees = []
    for _ in range(int(m[4])):
        n = int(next(lines).split(" ")[1])
        trees.append(np.array([[float(v) for v in next(lines).split(" ")] for _ in range(n)]))
    r = next(lines).split(" ")
    if r[0] != "ref" or r[1] != m[1]:
        raise ValueError("ref 줄이 맞지 않다")
    ref = np.array([float(v) for v in r[3 : 3 + int(r[2])]])
    return Trees(m[1], int(m[2]), float(m[3]), trees, ref)
