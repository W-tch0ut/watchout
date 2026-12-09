"""워치에 넣은 낙상 모델 파일과 같은 계산 확인 표가 지금 Python 특징 계산과 맞는지 (#214).

Kotlin `FallModelTest`는 같은 표(`fall_model_vectors.txt`)로 워치 계산을 확인한다.
그 표는 다시 학습할 때만 새로 만들어져서, 다시 학습하지 않고 `v1feats`·`v2feats`를 바꾸면
Kotlin 테스트는 옛 값으로 계속 통과한다. 이 테스트가 Python 쪽에서도 같은 표로 점수를
다시 계산해 그런 어긋남을 잡는다. 실제 녹화는 쓰지 않는다 (표의 창은 학습 스크립트가 만든 가짜 창).
"""

from pathlib import Path

import numpy as np
import pytest

from tools import tree_export
from tools.fall_model import train_export as te

ROOT = Path(__file__).resolve().parents[3]
MODEL = ROOT / "android/gesture/src/main/resources/fall_model.txt"
VECTORS = ROOT / "android/gesture/src/test/resources/fall_model_vectors.txt"


def _model():
    lines = tree_export.content_lines(MODEL.read_text(encoding="utf-8"))
    head = next(lines).split(" ")
    assert head[:2] == ["fallmodel", "1"]
    meta = dict(zip(head[2::2], head[3::2], strict=True))
    return meta, {"v1": tree_export.read_model(lines), "v2": tree_export.read_model(lines)}


def _vectors():
    out, rows = [], []
    for line in tree_export.content_lines(VECTORS.read_text(encoding="utf-8")):
        if line == "window":
            rows = []
        elif line.startswith("expect"):
            out.append((np.array(rows), [float(v) for v in line.split(" ")[1:]]))
        else:
            rows.append([float(v) for v in line.split(" ")])
    return out


def test_model_header_matches_training_constants():
    meta, models = _model()
    assert int(meta["fs"]) == te.FS
    assert int(meta["pre"]) == te.PRE
    assert int(meta["post"]) == te.POST
    assert float(meta["cut"]) == te.CUT
    assert models["v1"].n_features == 17
    assert models["v2"].n_features == 11


def test_python_features_give_the_same_scores_as_the_vectors():
    _, models = _model()
    vectors = _vectors()
    assert len(vectors) == 4
    for window, (p1, p2, score) in vectors:
        assert window.shape == (te.PRE + te.POST, 6)
        got1 = models["v1"].proba(te.v1feats(window[None])[0])
        got2 = models["v2"].proba(te.v2feats(window[None])[0])
        assert got1 == pytest.approx(p1, abs=1e-6)
        assert got2 == pytest.approx(p2, abs=1e-6)
        got = (models["v1"].rank(got1) + models["v2"].rank(got2)) / 2
        assert got == pytest.approx(score, abs=1e-6)
