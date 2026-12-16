"""손목 카메라 '5장 중 3장' 투표 시험 — 진짜 카메라 대신 정해 둔 인식 결과를 차례로 돌려줌.

.venv\\Scripts\\python.exe -m pytest tests/test_grip_vote.py -q
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision.grip_align import GripAligner  # noqa: E402


def box(name, cx, cy, half=20):
    """가운데 (cx, cy) 인 상자 하나 (인식 결과 모양)"""
    return {
        "name": name,
        "box": (cx - half, cy - half, cx + half, cy + half),
        "area": (2 * half) ** 2 / (480 * 640),
    }


def aligner(frames, ids=None):
    """frames: 사진마다 인식 결과 목록. 다 쓰면 마지막 것을 계속 돌려줌. ids: 사진마다 번호 (같은 번호 = 같은 사진)"""
    it = iter(zip(frames, ids or range(len(frames)), strict=False))
    last = ([], None)

    def look():
        nonlocal last
        last = next(it, last)
        return last[0]

    return GripAligner(
        look,
        calib={"target_px": [240, 320], "J": [[1, 0], [0, 1]]},
        log=lambda *_: None,
        frame_gap=0,
        frame_id=(lambda: last[1]) if ids else None,
    )


def test_one_flicker_is_ignored():
    # 의자를 한 번만 휴대폰으로 착각 → 무시 (예전엔 한 장만 보고 팔이 따라갔음)
    frames = [[box("phone", 100, 100)], [], [], [], []]
    assert aligner(frames).find(["phone"]) is None


def test_steady_object_found_with_median():
    # 5장 중 4장에 보이고 위치가 조금씩 흔들림 → 찾음, 위치는 가운데 값
    frames = [
        [box("cup", 200, 300)],
        [box("cup", 204, 302)],
        [],
        [box("cup", 198, 299)],
        [box("cup", 202, 301)],
    ]
    u, v = aligner(frames).find(["cup"])
    assert abs(u - 201) <= 1 and abs(v - 300.5) <= 1


def test_two_of_five_is_not_enough():
    frames = [[box("cup", 200, 300)], [], [box("cup", 201, 300)], [], []]
    assert aligner(frames).find(["cup"]) is None


def test_jumping_box_is_not_merged():
    # 같은 이름이라도 자리가 크게 다르면 같은 물체로 세지 않음 (흔들리는 착각 상자)
    frames = [
        [box("cup", 50, 50)],
        [box("cup", 400, 600)],
        [box("cup", 50, 600)],
        [box("cup", 400, 50)],
        [],
    ]
    assert aligner(frames).find(["cup"]) is None


def test_other_names_do_not_count():
    frames = [[box("remote", 200, 300)]] * 5
    frames = [[box("remote", 200 + i, 300)] for i in range(5)]
    assert aligner(frames).find(["cup"]) is None


def test_same_frame_is_counted_once():
    # 카메라가 멈춰 같은 번호의 사진만 계속 오면 표가 하나뿐 → '찾음' 이 아님
    frames = [[box("cup", 200, 300)]] * 20
    assert aligner(frames, ids=[7] * 20).find(["cup"]) is None


def test_identical_boxes_in_different_frames_count():
    # 멈춘 팔: 서로 다른 사진인데 상자가 똑같이 나와도 각각 한 표 (GPT 리뷰 지적)
    frames = [[box("cup", 200, 300)]] * 5
    assert aligner(frames, ids=[1, 2, 3, 4, 5]).find(["cup"]) is not None
    assert aligner(frames).find(["cup"]) is not None  # 번호가 없을 때도


def test_step_uses_vote():
    # 목표점에서 10px 떨어진 물체가 꾸준히 보이면 → 옮길 양이 나옴
    frames = [[box("cup", 230 + (i % 2), 320)] for i in range(5)]
    move = aligner(frames).step(["cup"])
    assert move is not None and move != (0.0, 0.0)


def test_step_records_voted_point_and_target():
    frames = [[box("cup", 230, 320)], [box("cup", 231, 320)], [box("cup", 232, 320)], [], []]
    grip = aligner(frames)
    assert grip.step(["cup"]) is not None
    assert grip.last_measurement["target_px"] == [240, 320]
    assert grip.last_measurement["detected_px"] == (231.0, 320.0)
    assert grip.last_measurement["vote_points_px"] == (
        (230.0, 320.0),
        (231.0, 320.0),
        (232.0, 320.0),
    )

    assert grip.step(["cup"]) is None
    assert grip.last_measurement["detected_px"] is None
    assert grip.last_measurement["vote_points_px"] == ()
