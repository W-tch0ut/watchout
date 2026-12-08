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
    """학습한 HistGradientBoostingClassifier(두 갈래) → (baseline, 트리마다 마디 배열)"""
    baseline = float(np.ravel(model._baseline_prediction)[0])
    return baseline, [pred.nodes for (pred,) in model._predictors]
