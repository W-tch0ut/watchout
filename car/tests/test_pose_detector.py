"""pose_detector 테스트. 헤일로 없이 알려진 사람을 날 출력 모양으로 거꾸로 만들어 풀어 본다."""

import numpy as np
import pytest

from car.fall_judge import FallJudgeConfig, Posture, read_posture
from car.person_detector import Letterbox
from car.pose_detector import (
    BOX_CHANNELS,
    DFL_BINS,
    KEYPOINT_CHANNELS,
    HailoPoseDetector,
    decode_pose,
    to_observations,
)

MODEL = 640
GRIDS = (80, 40, 20)  # 칸 크기 8·16·32픽셀
SURE = 20.0  # 소프트맥스에서 거의 1이 되는 값


def empty_outputs(batch=True):
    out = {}
    for n, grid in enumerate(GRIDS):
        shape = (grid, grid)
        parts = {
            f"box{n}": np.zeros((*shape, BOX_CHANNELS), np.float32),
            f"score{n}": np.zeros((*shape, 1), np.float32),
            f"kpt{n}": np.zeros((*shape, KEYPOINT_CHANNELS), np.float32),
        }
        for name, arr in parts.items():
            out[name] = arr[np.newaxis] if batch else arr
    return out


def put_person(out, grid, row, col, score, dist, joints, conf_logit=3.0):
    """칸 (row, col)에 사람 하나. dist: 칸 가운데에서 왼·위·오른·아래 거리(칸 단위, 0~15 정수).
    joints: 관절 17개 (x, y) 모델 픽셀."""
    n = GRIDS.index(grid)
    stride = MODEL / grid
    box = out[f"box{n}"].reshape(-1, grid, grid, BOX_CHANNELS)[0]
    for side, d in enumerate(dist):
        box[row, col, side * DFL_BINS + d] = SURE
    out[f"score{n}"].reshape(-1, grid, grid, 1)[0][row, col, 0] = score
    kpt = out[f"kpt{n}"].reshape(-1, grid, grid, KEYPOINT_CHANNELS)[0]
    for k, (x, y) in enumerate(joints):
        kpt[row, col, 3 * k] = (x / stride - col) / 2.0
        kpt[row, col, 3 * k + 1] = (y / stride - row) / 2.0
        kpt[row, col, 3 * k + 2] = conf_logit


def standing_joints(cx, top, height):
    """서 있는 사람 관절 (세로로 늘어섬). 어깨 5·6, 엉덩이 11·12."""
    ys = np.linspace(top, top + height, 17)
    return [(cx + (5 if k % 2 else -5), float(ys[k])) for k in range(17)]


def test_one_person_is_decoded_to_model_pixels():
    out = empty_outputs()
    joints = standing_joints(cx=328.0, top=120.0, height=300.0)
    # 40×40 칸(16픽셀), 칸 (16, 20) 가운데 = (328, 264)
    put_person(out, 40, 16, 20, 0.9, dist=(3, 9, 3, 10), joints=joints)

    people = decode_pose(out, MODEL)

    assert len(people) == 1
    p = people[0]
    assert p.score == pytest.approx(0.9)
    assert p.box == pytest.approx((328 - 48, 264 - 144, 328 + 48, 264 + 160), abs=0.5)
    assert p.keypoints.shape == (17, 3)
    assert p.keypoints[:, :2] == pytest.approx(np.array(joints), abs=0.01)
    assert p.keypoints[:, 2] == pytest.approx(1 / (1 + np.exp(-3.0)), abs=1e-4)


def test_low_score_is_skipped():
    out = empty_outputs()
    put_person(out, 20, 5, 5, 0.2, dist=(2, 4, 2, 4), joints=standing_joints(176, 50, 200))
    assert decode_pose(out, MODEL, min_score=0.3) == []


def test_same_person_found_twice_is_kept_once():
    out = empty_outputs()
    joints = standing_joints(328, 120, 300)
    put_person(out, 40, 16, 20, 0.6, dist=(3, 9, 3, 10), joints=joints)
    put_person(out, 80, 33, 41, 0.8, dist=(6, 18 - 3, 6, 15), joints=joints)  # 거의 같은 상자

    people = decode_pose(out, MODEL)

    assert len(people) == 1
    assert people[0].score == pytest.approx(0.8)


def test_two_people_are_kept_highest_score_first():
    out = empty_outputs()
    put_person(out, 40, 16, 8, 0.5, dist=(2, 6, 2, 6), joints=standing_joints(136, 170, 190))
    put_person(out, 40, 16, 30, 0.9, dist=(2, 6, 2, 6), joints=standing_joints(488, 170, 190))

    people = decode_pose(out, MODEL)

    assert [round(p.score, 2) for p in people] == [0.9, 0.5]


def test_outputs_without_batch_axis_and_any_names_work():
    out = empty_outputs(batch=False)
    put_person(out, 20, 10, 10, 0.7, dist=(1, 3, 1, 3), joints=standing_joints(336, 240, 150))
    assert len(decode_pose(out, MODEL)) == 1


def test_missing_output_is_an_error_not_a_silent_miss():
    out = empty_outputs()
    del out["kpt1"]
    with pytest.raises(ValueError):
        decode_pose(out, MODEL)


def test_observation_is_in_original_image_pixels():
    out = empty_outputs()
    joints = standing_joints(328, 120, 300)
    put_person(out, 40, 16, 20, 0.9, dist=(3, 9, 3, 10), joints=joints)
    letterbox = Letterbox.fit(1280, 960, MODEL, MODEL)  # 반으로 줄여 넣었음

    obs = to_observations(decode_pose(out, MODEL), letterbox, 1280, 960, stamp=12.5)[0]

    assert obs.stamp == 12.5
    assert obs.box == pytest.approx((560, 240, 752, 848), abs=1.0)
    assert obs.keypoints[5, :2] == pytest.approx(np.array(joints[5]) * 2, abs=0.05)


def test_box_outside_the_photo_is_clipped():
    out = empty_outputs()
    # 640×480 사진의 아래쪽 160줄은 빈 칸: 그쪽으로 넘친 상자는 사진 끝에서 자른다
    put_person(out, 20, 13, 1, 0.9, dist=(3, 4, 2, 5), joints=standing_joints(48, 300, 170))
    letterbox = Letterbox.fit(640, 480, MODEL, MODEL)

    obs = to_observations(decode_pose(out, MODEL), letterbox, 640, 480, stamp=0.0)[0]

    assert obs.box[0] == 0.0 and obs.box[3] == 480.0
    assert obs.keypoints[:, 1].max() <= 480.0


def test_lying_person_is_read_as_lying_by_the_fall_judge():
    """풀어 낸 관절이 쓰러짐 판단(FallJudge)에 그대로 들어가는지: 어깨·엉덩이가 가로로 누움."""
    out = empty_outputs()
    joints = [(200.0 + 15 * k, 400.0 + (3 if k % 2 else -3)) for k in range(17)]
    put_person(out, 40, 25, 20, 0.5, dist=(8, 2, 8, 2), joints=joints)
    letterbox = Letterbox.fit(640, 480, MODEL, MODEL)

    obs = to_observations(decode_pose(out, MODEL), letterbox, 640, 480, stamp=0.0)[0]

    assert read_posture(obs, FallJudgeConfig()).posture is Posture.LYING


def test_detect_before_open_raises():
    with pytest.raises(RuntimeError):
        HailoPoseDetector().detect(np.zeros((480, 640, 3), np.uint8), stamp=0.0)
