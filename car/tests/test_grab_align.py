import pytest

from car.grab_align import AlignKind, GrabAlignConfig, GrabAligner, GripMeasure


def m(angle=0.0, fwd=0.0, left=0.0):
    return GripMeasure(angle, fwd, left)


def test_lined_up_grabs():
    assert GrabAligner().next_step(m(5.0, 1.0, -2.0)).kind is AlignKind.GRAB


def test_turns_first_when_rotated():
    step = GrabAligner().next_step(m(-25.0, 8.5, 6.4))  # 2026-12-15 실물 값

    assert step.kind is AlignKind.TURN
    assert step.value == pytest.approx(-25.0)


def test_one_axis_at_a_time_left_before_forward():
    aligner = GrabAligner()

    step = aligner.next_step(m(0.0, 8.5, 6.4))
    assert step.kind is AlignKind.STRAFE
    assert step.value == pytest.approx(6.4)
    step = aligner.next_step(m(0.0, 8.5, 1.0))
    assert step.kind is AlignKind.MOVE
    assert step.value == pytest.approx(8.5)


def test_steps_are_limited():
    aligner = GrabAligner()

    assert aligner.next_step(m(-60.0)).value == pytest.approx(-30.0)
    assert aligner.next_step(m(0.0, 20.0, 0.0)).value == pytest.approx(10.0)
    assert aligner.next_step(m(0.0, 0.0, -20.0)).value == pytest.approx(-10.0)


def test_flips_turn_sign_once_when_turning_made_it_worse():
    aligner = GrabAligner()
    first = aligner.next_step(m(20.0))
    assert first.value == pytest.approx(20.0)

    second = aligner.next_step(m(38.0))  # 돌았더니 더 돌아가 보임 → 부호가 반대

    assert aligner.turn_sign == -1.0
    assert second.value == pytest.approx(-30.0)
    aligner.next_step(m(45.0))  # 한 번만 뒤집는다
    assert aligner.turn_sign == -1.0


def test_keeps_sign_when_turning_helped():
    aligner = GrabAligner()
    aligner.next_step(m(25.0))

    step = aligner.next_step(m(14.0))

    assert aligner.turn_sign == 1.0
    assert step.value == pytest.approx(14.0)


def test_angle_only_then_needs_offset():
    aligner = GrabAligner()
    assert aligner.next_step(GripMeasure(35.0)).kind is AlignKind.TURN
    step = aligner.next_step(GripMeasure(5.0))

    assert step.kind is AlignKind.GIVE_UP
    assert step.reason == "no_offset"


def test_gives_up_when_not_seen_or_too_many_moves():
    assert GrabAligner().next_step(None).reason == "not_seen"
    aligner = GrabAligner(GrabAlignConfig(max_moves=2))
    aligner.next_step(m(0.0, 0.0, 9.0))
    aligner.next_step(m(0.0, 0.0, 9.0))

    step = aligner.next_step(m(0.0, 0.0, 9.0))

    assert step.kind is AlignKind.GIVE_UP
    assert step.reason == "too_many_moves"
    assert aligner.moves == 2


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            {"result": "measured", "angle": -25.0, "offset_cm": [8.5, 6.4]},
            GripMeasure(-25.0, 8.5, 6.4),
        ),
        ({"result": "failed", "reason": "turned", "angle": 40}, GripMeasure(40.0)),
        ({"result": "measured", "offset_cm": [1, 2]}, GripMeasure(None, 1.0, 2.0)),
        ({"result": "failed", "reason": "not_seen"}, None),
        ({"angle": "x", "offset_cm": [1]}, None),
        ({"angle": True, "offset_cm": [None, 2]}, None),
        ({"angle": float("nan")}, None),
        (None, None),
        ("nope", None),
    ],
)
def test_from_reply(reply, expected):
    assert GripMeasure.from_reply(reply) == expected


@pytest.mark.parametrize(
    "field", ["angle_ok_deg", "offset_ok_cm", "max_turn_deg", "max_step_cm", "max_moves"]
)
def test_rejects_non_positive_config(field):
    with pytest.raises(ValueError):
        GrabAlignConfig(**{field: 0})
