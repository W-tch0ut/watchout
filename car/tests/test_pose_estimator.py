"""pose_estimator 테스트 (#46).

헤일로 없이 YOLOv8-Pose 출력 모양의 가짜 배열로 풀기 부분만 확인한다.
"""

import numpy as np
import pytest

from car.fall_detector import NUM_KEYPOINTS
from car.person_detector import Letterbox
from car.pose_estimator import DFL_BINS, HailoPoseEstimator, parse_pose_outputs

MODEL = 640
LOW = -10.0  # sigmoid 하면 거의 0 인 점수 (사람 없음)


def empty_outputs() -> dict[str, np.ndarray]:
    """칸 크기 8·16·32 의 (상자 64, 점수 1, 관절 51) 출력. 모두 사람 없음"""
    outs = {}
    for stride in (8, 16, 32):
        n = MODEL // stride
        outs[f"box{stride}"] = np.zeros((1, n, n, 4 * DFL_BINS), np.float32)
        outs[f"score{stride}"] = np.full((1, n, n, 1), LOW, np.float32)
        outs[f"kpt{stride}"] = np.zeros((1, n, n, NUM_KEYPOINTS * 3), np.float32)
    return outs


def put_person(outs, stride, gx, gy, dist_cells, kpts_px, score_logit=5.0, kpt_logit=5.0):
    """칸 (gx, gy) 에 사람 한 명.

    상자 네 방향 거리 = dist_cells 칸, 관절 = kpts_px (모델 입력 픽셀)
    """
    outs[f"score{stride}"][0, gy, gx, 0] = score_logit
    box = np.full((4, DFL_BINS), -20.0, np.float32)
    box[np.arange(4), dist_cells] = 20.0  # 한 칸에 확률이 몰림 → 기댓값 = 그 칸 번호
    outs[f"box{stride}"][0, gy, gx] = box.reshape(-1)
    raw = np.zeros((NUM_KEYPOINTS, 3), np.float32)
    raw[:, 0] = (kpts_px[:, 0] / stride - gx) / 2.0  # x = (값 × 2 + gx) × stride 의 거꾸로
    raw[:, 1] = (kpts_px[:, 1] / stride - gy) / 2.0
    raw[:, 2] = kpt_logit
    outs[f"kpt{stride}"][0, gy, gx] = raw.reshape(-1)


KPTS = np.stack([np.linspace(100, 260, NUM_KEYPOINTS), np.linspace(150, 300, NUM_KEYPOINTS)], 1)


def test_one_person_is_decoded_to_image_pixels():
    outs = empty_outputs()
    put_person(outs, 16, gx=10, gy=12, dist_cells=[3, 3, 3, 3], kpts_px=KPTS)

    poses = parse_pose_outputs(outs, Letterbox.fit(640, 480, MODEL, MODEL), 640, 480)

    assert len(poses) == 1
    pose = poses[0]
    assert pose.score == pytest.approx(1 / (1 + np.exp(-5.0)))
    assert pose.keypoints[:, :2] == pytest.approx(KPTS, abs=1e-3)
    assert np.all(pose.keypoints[:, 2] > 0.99)


def test_no_person_gives_empty_list():
    assert (
        parse_pose_outputs(empty_outputs(), Letterbox.fit(640, 480, MODEL, MODEL), 640, 480) == []
    )


def test_scores_already_between_0_and_1_are_used_as_is():
    outs = empty_outputs()
    for stride in (8, 16, 32):
        outs[f"score{stride}"][:] = 0.0  # 이미 sigmoid 한 모델: 0~1
    put_person(outs, 8, gx=20, gy=20, dist_cells=[2, 2, 2, 2], kpts_px=KPTS, score_logit=0.8)
    outs["kpt8"][0, 20, 20, 2::3] = 0.7

    pose = parse_pose_outputs(outs, Letterbox.fit(640, 480, MODEL, MODEL), 640, 480)[0]

    assert pose.score == pytest.approx(0.8)
    assert pose.keypoints[:, 2] == pytest.approx(0.7)


def test_same_person_in_neighbor_cells_is_kept_once():
    outs = empty_outputs()
    put_person(outs, 16, gx=10, gy=12, dist_cells=[3, 3, 3, 3], kpts_px=KPTS, score_logit=5.0)
    put_person(outs, 16, gx=11, gy=12, dist_cells=[4, 3, 2, 3], kpts_px=KPTS, score_logit=3.0)
    far_away = KPTS + [300, 0]
    put_person(outs, 32, gx=15, gy=6, dist_cells=[2, 2, 2, 2], kpts_px=far_away, score_logit=4.0)

    poses = parse_pose_outputs(outs, Letterbox.fit(640, 480, MODEL, MODEL), 640, 480)

    assert len(poses) == 2  # 이웃 칸의 같은 사람은 하나로, 떨어진 사람은 따로
    assert poses[0].score > poses[1].score


def test_letterbox_scale_is_undone():
    outs = empty_outputs()
    put_person(outs, 16, gx=10, gy=12, dist_cells=[3, 3, 3, 3], kpts_px=KPTS)

    pose = parse_pose_outputs(outs, Letterbox.fit(1280, 960, MODEL, MODEL), 1280, 960)[0]

    assert pose.keypoints[:, :2] == pytest.approx(KPTS * 2, abs=1e-2)  # 반으로 줄여 넣었으니 2배


def test_unknown_or_incomplete_outputs_are_ignored():
    outs = empty_outputs()
    put_person(outs, 16, gx=10, gy=12, dist_cells=[3, 3, 3, 3], kpts_px=KPTS)
    del outs["kpt16"]  # 칸 크기 16 묶음이 모자람
    outs["extra"] = np.ones((1, 10, 10, 7), np.float32)  # 모르는 모양

    assert parse_pose_outputs(outs, Letterbox.fit(640, 480, MODEL, MODEL), 640, 480) == []


def test_estimate_before_open_raises():
    with pytest.raises(RuntimeError):
        HailoPoseEstimator("x.hef").estimate(np.zeros((480, 640, 3), np.uint8))
