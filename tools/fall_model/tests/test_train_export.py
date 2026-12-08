"""낙상 모델 학습 스크립트 테스트 (#163). 가짜 센서 값만 쓴다 (실제 녹화 없음)."""

import numpy as np

from tools.fall_model import train_export as te


def _still(n):
    acc = np.tile([0.0, 0.0, 1.0], (n, 1))
    return acc, np.zeros((n, 3))


def test_candidate_is_peak_over_1_6g_and_one_second_apart():
    acc, _ = _still(600)
    acc[200] = [0, 0, 3.0]
    acc[220] = [0, 0, 2.0]  # 같은 충격 안의 작은 봉우리
    acc[400] = [0, 0, 1.5]  # 1.6g 아래
    assert te.candidates(acc) == [200]


def test_candidate_needs_full_window():
    acc, _ = _still(300)
    acc[30] = [0, 0, 3.0]  # 앞 60칸이 없다
    acc[250] = [0, 0, 3.0]  # 뒤 140칸이 없다
    assert te.candidates(acc) == []


def test_window_shape_and_peak_position():
    acc, gyr = _still(400)
    acc[200] = [0, 0, 3.0]
    w = te.window(acc, gyr, 200)
    assert w.shape == (te.PRE + te.POST, 6)
    assert w[te.PRE, 2] == 3.0


def test_feature_counts_match_kotlin():
    # FallModel.kt: v1 17개, v2 11개
    ws = np.stack(te.synthetic_windows(np.random.default_rng(0)))
    assert te.v1feats(ws).shape == (4, 17)
    assert te.v2feats(ws).shape == (4, 11)


def test_still_window_features():
    acc, gyr = _still(te.PRE + te.POST)
    acc[te.PRE] = [0, 0, 3.0]
    f1 = te.v1feats(te.window(acc, gyr, te.PRE)[None])[0]
    assert f1[0] == 3.0  # 충격 크기
    assert f1[2] == 0  # 자유낙하 칸 수
    assert abs(f1[10] - 1) < 1e-6  # 손목 방향 그대로 (cos = 1)
    f2 = te.v2feats(te.window(acc, gyr, te.PRE)[None])[0]
    assert f2[1] < 0.5  # 처음과 끝 방향 각도 약 0° (unit의 1e-6 때문에 약 0.1°)


def test_session_grid_resamples_to_50hz_in_g(tmp_path):
    p = tmp_path / "s.csv"
    lines = ["# watchout session v1,hand=LEFT", "epoch_ms,sensor,values..."]
    for k in range(101):  # 100Hz 1초
        t = 1000 + k * 10
        lines += [f"{t},acc,0,0,9.81", f"{t},gyr,0,{k / 100},0", f"{t},ppg,1"]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    A, G, t0 = te.session_grid(p)
    assert t0 == 1000
    assert len(A) == 50
    assert np.allclose(A[:, 2], 1.0)
    assert np.isclose(G[25, 1], 0.5)
