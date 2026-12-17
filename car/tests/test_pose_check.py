"""pose_check 화면 한 줄 테스트 (ROS·헤일로 없이)."""

import numpy as np

from car.fall_judge import FallJudgeConfig, PoseObservation
from car.pose_check import describe_people


def person(score, box, joints=None, conf=0.9):
    kpts = None
    if joints is not None:
        kpts = np.array([(x, y, conf) for x, y in joints], dtype=np.float32)
    return PoseObservation(score=score, box=box, keypoints=kpts, stamp=0.0)


def test_no_people():
    assert describe_people([], FallJudgeConfig()) == "사람 0"


def test_lying_person_by_tilt_uses_the_best_score():
    lying = [(100.0 + 20 * k, 300.0) for k in range(17)]
    standing = [(320.0, 50.0 + 20 * k) for k in range(17)]
    people = [
        person(0.4, (90, 280, 440, 330), lying),
        person(0.9, (300, 40, 340, 400), standing),
    ]

    line = describe_people(people, FallJudgeConfig())

    assert line.startswith("사람 2  점수 0.90")
    assert "서있음/앉음 (tilt" in line
    assert "관절 17/17" in line


def test_without_joints_falls_back_to_box_shape():
    line = describe_people([person(0.5, (0, 200, 300, 300))], FallJudgeConfig())
    assert "가로/세로 3.00" in line and "관절 0/17" in line and "누움 (box 3.0)" in line
