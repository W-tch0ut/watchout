"""fall_judge 테스트 (#46). 실제 사진 대신 가짜 사람 상자와 관절 좌표를 쓴다."""

import numpy as np
import pytest

from car.fall_judge import (
    FallJudge,
    FallJudgeConfig,
    PoseObservation,
    Posture,
    read_posture,
    torso_tilt_deg,
)

CFG = FallJudgeConfig()


def keypoints(shoulder=(100, 100), hip=(100, 200), seen=(5, 6, 11, 12)):
    """어깨 두 점은 shoulder 근처, 엉덩이 두 점은 hip 근처에 둔 17×3 관절. seen만 보이게."""
    kp = np.zeros((17, 3))
    for i, (x, y) in {5: shoulder, 6: shoulder, 11: hip, 12: hip}.items():
        kp[i] = (x, y, 0.9 if i in seen else 0.1)
    return kp


def person(box=(0, 0, 100, 200), kp=None, score=0.9, stamp=0.0):
    return PoseObservation(score=score, box=box, keypoints=kp, stamp=stamp)


STANDING = person(box=(0, 0, 60, 200), kp=keypoints((100, 100), (100, 200)))
LYING = person(box=(0, 0, 220, 80), kp=keypoints((100, 100), (220, 110)))
LYING_NO_JOINTS = person(box=(0, 0, 300, 60))  # 하늘 보고 누워 관절을 못 잡음 (실물 3.6~7.2)
SITTING_BOX = person(box=(0, 0, 100, 160))


def test_tilt_zero_when_torso_vertical_and_ninety_when_flat():
    assert torso_tilt_deg(keypoints((100, 100), (100, 200)), 0.5, 15) == pytest.approx(0.0)
    assert torso_tilt_deg(keypoints((100, 100), (200, 100)), 0.5, 15) == pytest.approx(90.0)


def test_tilt_uses_one_side_when_other_is_hidden():
    kp = keypoints((100, 100), (200, 100), seen=(5, 12))  # 왼어깨·오른엉덩이만 보임
    assert torso_tilt_deg(kp, 0.5, 15) == pytest.approx(90.0)


def test_tilt_unknown_without_shoulders_or_hips_or_when_too_short():
    assert torso_tilt_deg(keypoints(seen=(5, 6)), 0.5, 15) is None
    assert torso_tilt_deg(keypoints((100, 100), (105, 105)), 0.5, 15) is None


def test_tilt_rejects_wrong_shape():
    with pytest.raises(ValueError):
        torso_tilt_deg(np.zeros((5, 3)), 0.5, 15)


def test_posture_from_tilt_first():
    assert read_posture(STANDING, CFG).posture is Posture.UPRIGHT
    reading = read_posture(LYING, CFG)
    assert reading.posture is Posture.LYING
    assert reading.method == "tilt"


def test_tilt_beats_box_shape():
    # 상자는 가로로 길어도(팔을 벌림) 몸통이 서 있으면 서 있음
    obs = person(box=(0, 0, 250, 200), kp=keypoints((100, 100), (100, 200)))
    assert read_posture(obs, CFG).posture is Posture.UPRIGHT


def test_half_reclined_tilt_is_unknown():
    obs = person(kp=keypoints((100, 100), (145, 200)))  # 약 24°: 서 있음
    reclined = person(kp=keypoints((100, 100), (200, 160)))  # 약 59°: 모름
    assert read_posture(obs, CFG).posture is Posture.UPRIGHT
    assert read_posture(reclined, CFG).posture is Posture.UNKNOWN


def test_box_shape_when_joints_missing():
    reading = read_posture(LYING_NO_JOINTS, CFG)
    assert reading.posture is Posture.LYING
    assert reading.method == "box"
    assert reading.value == pytest.approx(300 / 60)
    assert read_posture(SITTING_BOX, CFG).posture is Posture.UPRIGHT
    assert read_posture(person(box=(0, 0, 100, 100)), CFG).posture is Posture.UNKNOWN
    # 앉아서 다리를 뻗으면 상자가 1.3까지 넓어졌다 (실물) → 누움이 아니라 모름
    assert read_posture(person(box=(0, 0, 130, 100)), CFG).posture is Posture.UNKNOWN


def feed(judge, obs, start, end, step=0.2):
    verdict = None
    t = start
    while t <= end + 1e-9:
        verdict = judge.update(obs, t)
        t += step
    return verdict


def test_lying_for_three_seconds_is_a_fall():
    judge = FallJudge()

    early = feed(judge, LYING, 0.0, 2.8)
    late = feed(judge, LYING, 3.0, 3.2)

    assert not early.fallen
    assert late.fallen
    assert late.lying_s == pytest.approx(3.2)


def test_lying_without_joints_is_also_a_fall():
    assert feed(FallJudge(), LYING_NO_JOINTS, 0.0, 3.0).fallen


def test_sitting_up_for_a_second_resets():
    judge = FallJudge()
    feed(judge, LYING, 0.0, 2.0)

    feed(judge, STANDING, 2.2, 3.2)
    verdict = feed(judge, LYING, 3.4, 5.4)

    assert not verdict.fallen
    assert verdict.lying_s == pytest.approx(2.0)


def test_single_upright_frame_while_lying_does_not_reset():
    # 실물: 누운 동안 한 장씩 "서 있음"(상자 0.6)이 섞였다
    judge = FallJudge()
    feed(judge, LYING, 0.0, 2.0)
    judge.update(SITTING_BOX, 2.2)

    assert feed(judge, LYING, 2.4, 3.0).fallen


def test_short_unknown_or_missing_frames_do_not_reset():
    judge = FallJudge()
    feed(judge, LYING, 0.0, 1.0)
    feed(judge, person(box=(0, 0, 100, 100)), 1.2, 1.8)  # 모름 0.8초
    judge.update(None, 2.0)  # 사람을 잠깐 놓침

    assert feed(judge, LYING, 2.2, 3.0).fallen


def test_long_unknown_resets():
    judge = FallJudge()
    feed(judge, LYING, 0.0, 1.0)
    feed(judge, person(box=(0, 0, 100, 100)), 1.2, 2.4)  # 모름 1.4초

    assert feed(judge, LYING, 2.6, 4.0).lying_s == pytest.approx(1.4)


def test_losing_person_resets():
    judge = FallJudge()
    feed(judge, LYING, 0.0, 2.0)

    gone = judge.update(None, 3.5)

    assert gone.lying_s == 0.0 and not gone.fallen
    assert gone.moving is None and gone.reading is None


def test_low_score_counts_as_not_seen():
    judge = FallJudge()

    verdict = feed(judge, person(box=(0, 0, 300, 60), score=0.2), 0.0, 4.0)

    assert not verdict.fallen


def test_still_person_is_not_moving():
    verdict = feed(FallJudge(), LYING, 0.0, 3.0)
    assert verdict.moving is False


def test_moving_person_is_moving():
    judge = FallJudge()
    t, x = 0.0, 0.0
    verdict = None
    while t <= 3.0:
        verdict = judge.update(person(box=(x, 0, x + 300, 60)), t)
        t, x = t + 0.2, x + 10  # 0.2초마다 10px → 2초에 100px
    assert verdict.moving is True


def test_moving_unknown_until_enough_time():
    assert FallJudge().update(LYING, 0.0).moving is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"lying_tilt_deg": 20},  # 서 있음 기준보다 작음
        {"lying_aspect": 0.5},
        {"upright_hold_s": 0},
        {"min_score": 1.5},
        {"confirm_s": 0},
        {"move_ratio": 0},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        FallJudgeConfig(**kwargs)


WRIST = FallJudgeConfig(image_height_px=480)


def test_thin_box_at_top_or_bottom_edge_is_not_lying_by_shape():
    # 2026-12-15 실물: 빈 곳 화면 맨 위 [230, 1, 380, 44] 조각을 사람으로 봄 (모양만 보면 누움)
    top = person(box=(230, 1, 380, 44))
    bottom = person(box=(100, 420, 300, 479))
    for sliver in (top, bottom):
        assert read_posture(sliver, CFG).posture is Posture.LYING  # 사진 높이를 모르면 예전대로
        reading = read_posture(sliver, WRIST)
        assert reading.posture is Posture.UNKNOWN
        assert reading.method == "edge"


def test_tall_enough_box_at_edge_and_tilt_are_still_trusted():
    # 머리가 차 반대쪽으로 누운 실물: 위 끝에 닿았지만 높이 138px → 모양 그대로
    assert read_posture(person(box=(59, 0, 637, 138)), WRIST).posture is Posture.LYING
    # 관절로 잰 기울기는 화면 끝이어도 믿는다
    flat = person(box=(0, 0, 220, 40), kp=keypoints((100, 20), (220, 25)))
    assert read_posture(flat, WRIST).posture is Posture.LYING
    # 화면 가운데의 얇은 상자는 그대로 누움
    assert read_posture(person(box=(100, 200, 300, 260)), WRIST).posture is Posture.LYING


def test_edge_settings_are_checked():
    with pytest.raises(ValueError):
        FallJudgeConfig(image_height_px=0)
    with pytest.raises(ValueError):
        FallJudgeConfig(edge_px=-1)
