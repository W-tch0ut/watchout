"""fall_flow 테스트 (#46). 진짜 팔·차·카메라 대신 가짜 사람 상자를 쓴다."""

import pytest

from car.fall_flow import FallFlow, FallFlowConfig, FallStage, pick_person
from car.fall_judge import PoseObservation
from car.object_search import Action, ActionKind, View

STEP = 0.2


def lying(u=320.0, score=0.6):
    """하늘 보고 누운 사람 (관절 없음, 가로로 긴 상자). u는 상자 가운데 x."""
    return PoseObservation(score, (u - 150, 300, u + 150, 360), None, 0.0)


def sitting(u=320.0):
    return PoseObservation(0.93, (u - 50, 100, u + 50, 260), None, 0.0)


def do_actions(flow, now):
    done = []
    while (action := flow.next_action()) is not None:
        done.append(action)
        flow.action_done(now)
    return done


def watch(flow, person, start, seconds):
    """start부터 seconds 동안 STEP마다 같은 사진을 넣는다. 마지막 시각을 돌려준다."""
    t = start
    for k in range(round(seconds / STEP) + 1):
        t = start + k * STEP
        flow.update(person, t)
        if not flow.observing:
            break
    return t


def test_start_raises_arm_and_looks_at_floor_first():
    flow = FallFlow()
    flow.start(0.0)

    assert do_actions(flow, 0.0) == [
        Action(ActionKind.ARM_POSE, "high_wide"),
        Action(ActionKind.ARM_TILT, -15.0),
    ]
    assert flow.view == View(0, 0, -15)


def test_lying_person_in_front_then_approach_then_confirm():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)

    t = watch(flow, lying(u=200), 0.5, 4.0)  # 화면 왼쪽에 누운 사람
    assert flow.stage is FallStage.APPROACH
    moves = do_actions(flow, t)
    kinds = [a.kind for a in moves]
    # 팔은 접지 않고(소파에 누운 사람도 보이게) 든 채로 보며 다가간다. 받침이 가운데라 돌릴 것 없음
    assert kinds == [ActionKind.CAR_TURN, ActionKind.CAR_APPROACH_WATCHING]
    turn = moves[0].value
    assert turn == pytest.approx((320 - 200) * 66 / 640, abs=0.1)  # 왼쪽 +
    assert flow.stage is FallStage.CONFIRM

    watch(flow, lying(), t + 0.5, 4.0)

    assert flow.stage is FallStage.DONE
    assert flow.result.confirmed
    assert flow.result.reason == "confirmed"
    assert flow.result.moving is False
    assert flow.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_person_seen_with_pan_centers_pan_before_turning_car():
    flow = FallFlow()
    flow.start(0.0)
    t = 0.0
    while flow.view.pan_deg != 60:
        do_actions(flow, t)
        t = watch(flow, None, t + 0.5, 5.0) + STEP
    do_actions(flow, t)
    tilt = flow.view.tilt_deg
    t = watch(flow, lying(), t + 0.5, 4.0)

    moves = do_actions(flow, t)

    assert moves == [
        Action(ActionKind.ARM_PAN, 0.0),
        Action(ActionKind.CAR_TURN, 60.0),
        Action(ActionKind.CAR_APPROACH_WATCHING),
    ]
    assert flow.view.tilt_deg == tilt  # 찾았던 숙임 각도 그대로 다시 확인
    assert flow.stage is FallStage.CONFIRM


def test_small_offset_does_not_turn_car():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)

    t = watch(flow, lying(u=330), 0.5, 4.0)

    assert ActionKind.CAR_TURN not in [a.kind for a in do_actions(flow, t)]


def test_bearing_adds_pan():
    flow = FallFlow()
    assert flow.bearing_of(lying(u=320), pan_deg=60) == pytest.approx(60)
    assert flow.bearing_of(lying(u=640), pan_deg=0) == pytest.approx(-33)  # 화면 오른쪽 끝


def test_not_fallen_on_recheck():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)
    t = watch(flow, lying(), 0.5, 4.0)
    do_actions(flow, t)

    watch(flow, sitting(), t + 0.5, 7.0)  # 가까이 가 보니 앉아 있음

    assert flow.stage is FallStage.DONE
    assert not flow.result.confirmed
    assert flow.result.reason == "not_fallen"


def test_empty_view_is_skipped_quickly():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)

    t = watch(flow, None, 0.5, 5.0)

    assert t - 0.5 == pytest.approx(1.6, abs=STEP)  # 1.5초 넘게 아무도 없으면 넘어감
    assert flow.next_action() == Action(ActionKind.ARM_TILT, 15.0)  # 다음: 정면(소파 높이)


def test_sitting_person_is_skipped_after_two_seconds():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)

    t = watch(flow, sitting(), 0.5, 5.0)

    assert 2.0 <= t - 0.5 <= 2.6
    assert flow.stage is FallStage.SCAN


def test_nobody_anywhere_is_not_found():
    flow = FallFlow()
    flow.start(0.0)
    t = 0.0
    while flow.stage is FallStage.SCAN:
        do_actions(flow, t)
        t = watch(flow, None, t + 0.5, 5.0) + STEP

    assert flow.stage is FallStage.DONE
    assert flow.result.reason == "not_found"
    assert flow.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_fallen_person_behind_car_is_found_after_turn():
    flow = FallFlow()
    flow.start(0.0)
    t = 0.0
    while flow.view.car_heading_deg == 0:
        do_actions(flow, t)
        t = watch(flow, None, t + 0.5, 5.0) + STEP
    do_actions(flow, t)
    t = watch(flow, lying(), t + 0.5, 4.0)

    assert flow.stage is FallStage.APPROACH


def test_time_limit():
    flow = FallFlow(FallFlowConfig(max_run_s=10.0))
    flow.start(0.0)
    do_actions(flow, 0.0)

    flow.update(None, 10.0)

    assert flow.stage is FallStage.DONE
    assert flow.result.reason == "time_limit"


def test_stop_ends_everything():
    flow = FallFlow()
    flow.start(0.0)

    flow.stop()

    assert flow.next_action() is None
    assert flow.update(lying(), 1.0) is FallStage.STOPPED
    assert flow.finish_actions() == []


def test_observe_window_must_cover_fall_confirm_time():
    with pytest.raises(ValueError):
        FallFlowConfig(observe_max_s=2.0)


def standing(u=600.0, score=0.9):
    return PoseObservation(score, (u - 40, 0, u + 40, 200), None, 0.0)


def test_pick_person_prefers_lying_shape_in_new_view():
    lying_one = lying(u=300, score=0.6)
    assert pick_person([standing(score=0.95), lying_one], None) is lying_one


def test_pick_person_keeps_following_same_box():
    before = lying(u=300).box
    moved = lying(u=320, score=0.5)
    assert pick_person([standing(u=330, score=0.95), moved], before) is moved


def test_pick_person_jumps_only_nearby_when_no_overlap():
    before = (100.0, 300.0, 140.0, 360.0)
    near = PoseObservation(0.5, (150, 300, 190, 360), None, 0.0)  # 가운데 50px 옆
    assert pick_person([near], before) is near
    assert pick_person([standing(u=600)], before) is None  # 멀리 있는 다른 사람은 안 고름


def test_pick_person_empty():
    assert pick_person([], None) is None


def scan_all(flow, person_for_view):
    """둘러보기를 끝까지. person_for_view(view)가 그 자리에서 볼 사람(또는 None)."""
    t = 0.0
    while flow.stage is FallStage.SCAN:
        do_actions(flow, t)
        t = watch(flow, person_for_view(flow.view), t + 0.5, 5.0) + STEP
    return t


def end_on(u=320.0):
    """발이 차 쪽인 누운 사람: 짧은 덩어리로 보여 서 있음도 누움도 아님 (실물 가로/세로 1.2)."""
    return PoseObservation(0.4, (u - 75, 200, u + 75, 325), None, 0.0)


def test_not_seen_on_recheck_is_unknown_not_not_fallen():
    flow = FallFlow()
    flow.start(0.0)
    do_actions(flow, 0.0)
    t = watch(flow, lying(), 0.5, 4.0)
    do_actions(flow, t)

    watch(flow, None, t + 0.5, 7.0)  # 가까이 가니 화면 밖으로 빠져 한 장도 안 보임

    assert not flow.result.confirmed
    assert flow.result.reason == "not_seen"


def test_unknown_person_seen_again_and_again_becomes_candidate():
    flow = FallFlow()
    flow.start(0.0)
    # 처음 방향, 받침 +30°, 화면 왼쪽(u=160)에서만 보임
    target = View(0, 30, -15)
    scan_all(flow, lambda view: end_on(u=160) if view == target else None)

    result = flow.result
    assert result.reason == "not_found"
    assert result.candidate_seen >= 3
    # 둘러보기가 끝난 차 방향(240°) 기준: 30 + 16.5 - 240 → -193.5 → +166.5
    assert result.candidate_deg == pytest.approx(166.5, abs=0.5)


def test_upright_or_jumping_sightings_are_not_candidates():
    flow = FallFlow()
    flow.start(0.0)
    target = View(0, 0, -15)
    scan_all(flow, lambda view: sitting() if view == target else None)
    assert flow.result.candidate_deg is None

    jumpy = FallFlow()
    jumpy.start(0.0)
    do_actions(jumpy, 0.0)
    for k in range(10):  # 매 장 400px씩 튐 → 같은 것으로 보지 않음
        jumpy.update(end_on(u=100 if k % 2 else 500), 0.5 + k * STEP)
    jumpy.update(None, 3.0)  # 1.5초 넘게 안 보임 → 다음 곳
    scan_all(jumpy, lambda view: None)
    assert jumpy.result.candidate_deg is None
