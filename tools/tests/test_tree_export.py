"""tree_export 테스트 (#163, #44): 워치 GradientTrees.kt가 읽는 글자 형식과 순위 계산."""

import io

import numpy as np
import pytest

from tools import tree_export

NODE = np.dtype(
    [
        ("value", "f8"),
        ("feature_idx", "u4"),
        ("num_threshold", "f8"),
        ("missing_go_to_left", "u1"),
        ("left", "u4"),
        ("right", "u4"),
        ("is_leaf", "u1"),
    ]
)


def _stump():
    """특징 0이 1.0 이하면 -2, 아니면 +2"""
    rows = [(0, 0, 1.0, 1, 1, 2, 0), (-2, 0, 0, 0, 0, 0, 1), (2, 0, 0, 0, 0, 0, 1)]
    return np.array(rows, dtype=NODE)


def test_tree_rows_order_matches_kotlin_reader():
    # 잎 특징 기준값 빈값왼쪽 왼쪽 오른쪽 값
    assert tree_export.tree_rows(_stump()) == ["0 0 1 1 1 2 0", "1 0 0 0 0 0 -2", "1 0 0 0 0 0 2"]


def test_write_model_block():
    out = io.StringIO()
    tree_export.write_model(out, "gate", 3, 0.25, [_stump(), _stump()], np.array([0.1, 0.5, 0.9]))
    lines = out.getvalue().splitlines()
    assert lines[0] == "model gate 3 0.25 2"
    assert lines[1] == "tree 3"
    assert lines[5] == "tree 3"
    assert lines[-1] == "ref gate 3 0.1 0.5 0.9"


def test_rank_matches_kotlin_interpolation():
    ref = np.array([0.1, 0.5, 0.9])
    assert tree_export.rank(ref, 0.05) == 0.0
    assert tree_export.rank(ref, 0.95) == 1.0
    assert tree_export.rank(ref, 0.3) == pytest.approx(0.25)
    assert tree_export.rank(ref, 0.9) == 1.0


def test_quantile_ref_has_points_from_min_to_max():
    ref = tree_export.quantile_ref(np.arange(11.0), points=5)
    assert ref.tolist() == [0.0, 2.5, 5.0, 7.5, 10.0]
