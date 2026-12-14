"""owner_find 테스트: 빛 찾기 둘러보기 → 다가가기 (가짜 빛 찾기 결과)."""

import pytest

from car.object_search import Action, ActionKind
from car.owner_find import (
    CARRY_POSE,
    OwnerFind,
    OwnerFindConfig,
    OwnerFindResult,
    OwnerStage,
    config_for_place,
)


def run_actions(flow, now=0.0):
    """남은 일을 다 했다고 알리고, 한 일 목록을 돌려준다."""
    done = []
    while (a := flow.next_action()) is not None:
        done.append(a)
        flow.action_done(now)
    return done


# 빛 찾기·돌기·다시 보기 동작은 받침 세 곳으로 본다 (기본 다섯 곳 순서는 아래 따로 확인)
THREE_PANS = (0.0, 60.0, -60.0)


def started(config=None):
    flow = OwnerFind(config if config is not None else OwnerFindConfig(pans_deg=THREE_PANS))
    flow.start(0.0)
    return flow


def test_start_raises_arm_then_observes_front():
    flow = started()

    # 받침을 가운데로 꼭 돌리고(지난번 각도가 남아 있을 수 있음),
    # 정면보다 15° 위를 본다 (서 있는 사람의 손목·가슴 높이까지)
    assert run_actions(flow) == [
        Action(ActionKind.ARM_POSE, "high_wide"),
        Action(ActionKind.ARM_PAN, 0.0),
        Action(ActionKind.ARM_TILT, 15.0),
    ]
    assert flow.observing
    assert flow.observe_from == pytest.approx(0.5)
    assert flow.view.pan_deg == 0.0


def found_at_pan_60(angle=-10.0):
    """받침 +60°에서 빛을 찾은 상태까지 간다."""
    flow = started()
    run_actions(flow)
    flow.beacon_seen(None, 2.0)  # 앞에 없음 → 받침 +60°
    assert run_actions(flow, 3.0) == [Action(ActionKind.ARM_PAN, 60.0)]
    flow.beacon_seen(angle, 5.0)
    return flow


def test_beacon_found_centers_pan_and_turns_with_arm_up():
    flow = found_at_pan_60(-10.0)  # 화면 가운데에서 오른쪽 10° → 차 기준 50°

    # 팔은 든 채(carry로 내리지 않고) 받침만 가운데로, 차를 빛 쪽으로
    assert flow.stage is OwnerStage.VERIFY
    assert run_actions(flow, 6.0) == [
        Action(ActionKind.ARM_PAN, 0.0),
        Action(ActionKind.CAR_TURN, 50.0),
    ]
    assert flow.observing
    assert flow.observe_from == pytest.approx(6.5)
    assert (flow.view.car_heading_deg, flow.view.pan_deg) == (50.0, 0.0)


def test_beacon_ahead_after_turn_approaches_with_carry_pose():
    flow = found_at_pan_60(-10.0)
    run_actions(flow, 6.0)

    flow.beacon_seen(2.0, 8.0)  # 이제 정면(5° 안)

    assert flow.stage is OwnerStage.APPROACH
    assert run_actions(flow, 9.0) == [
        Action(ActionKind.ARM_POSE, CARRY_POSE),
        Action(ActionKind.CAR_APPROACH),
    ]
    assert flow.stage is OwnerStage.DONE
    assert flow.result.found
    assert flow.result.reason == "beacon"
    assert flow.result.by_beacon
    assert flow.result.bearing_deg == pytest.approx(50.0)


def test_beacon_off_by_more_than_5_deg_turns_again_then_checks():
    flow = found_at_pan_60(-10.0)
    run_actions(flow, 6.0)

    flow.beacon_seen(-8.0, 8.0)  # 덜 돌았다: 아직 오른쪽 8°

    assert flow.stage is OwnerStage.VERIFY
    assert run_actions(flow, 9.0) == [Action(ActionKind.CAR_TURN, -8.0)]
    assert flow.observing
    assert flow.view.car_heading_deg == pytest.approx(42.0)


def test_rechecks_at_most_twice_then_goes_anyway():
    flow = found_at_pan_60(-10.0)
    run_actions(flow, 6.0)
    for k in range(2):  # 두 번 더 돌고 다시 봄
        flow.beacon_seen(9.0, 8.0 + k)
        assert run_actions(flow, 8.0 + k) == [Action(ActionKind.CAR_TURN, 9.0)]

    flow.beacon_seen(7.0, 11.0)  # 세 번째도 어긋남 → 마지막으로 돌고 그냥 간다

    assert flow.stage is OwnerStage.APPROACH
    assert run_actions(flow, 12.0) == [
        Action(ActionKind.ARM_POSE, CARRY_POSE),
        Action(ActionKind.CAR_TURN, 7.0),
        Action(ActionKind.CAR_APPROACH),
    ]
    assert flow.result.reason == "beacon"


def test_beacon_missing_on_first_recheck_is_false_alarm_and_scan_continues():
    flow = found_at_pan_60(-10.0)  # 차 기준 50°에서 본 것 같았다
    run_actions(flow, 6.0)  # 받침 가운데, 차 +50°

    flow.beacon_seen(None, 8.0)  # 다시 보니 없다 → 다른 깜빡임을 착각한 것

    assert flow.stage is OwnerStage.SCAN
    assert not flow.by_beacon
    # 남은 곳(받침 -60°)으로: 차는 돈 만큼 되돌아온다
    assert run_actions(flow, 9.0) == [
        Action(ActionKind.CAR_TURN, -50.0),
        Action(ActionKind.ARM_PAN, -60.0),
    ]
    assert (flow.view.car_heading_deg, flow.view.pan_deg) == (0.0, -60.0)
    assert flow.observing


def test_false_alarm_then_nothing_found_falls_back_without_beacon():
    flow = started(OwnerFindConfig(car_turns=0, pans_deg=(0.0,), fallback_to_person=True))
    run_actions(flow)
    flow.beacon_seen(20.0, 2.0)
    run_actions(flow, 3.0)

    flow.beacon_seen(None, 5.0)

    assert flow.stage is OwnerStage.APPROACH
    run_actions(flow, 6.0)
    assert flow.result.reason == "nearest_person"
    assert not flow.result.by_beacon
    assert flow.result.bearing_deg is None


def test_beacon_gone_after_seen_on_recheck_trusts_current_heading():
    flow = found_at_pan_60(-10.0)
    run_actions(flow, 6.0)
    flow.beacon_seen(8.0, 8.0)  # 다시 보기에서 봤다 (진짜 빛), 더 돈다
    run_actions(flow, 9.0)

    flow.beacon_seen(None, 10.0)  # 그 뒤 안 보임 → 꺼진 것

    assert flow.stage is OwnerStage.APPROACH
    assert run_actions(flow, 11.0) == [
        Action(ActionKind.ARM_POSE, CARRY_POSE),
        Action(ActionKind.CAR_APPROACH),
    ]
    assert flow.result.reason == "beacon"


def test_beacon_straight_ahead_is_looked_at_again_in_place():
    flow = started()
    run_actions(flow)

    flow.beacon_seen(3.0, 2.0)  # 받침 0°, 5° 안 → 이미 정면이어도 한 번 더 본다

    assert flow.stage is OwnerStage.VERIFY
    assert run_actions(flow, 2.0) == []  # 움직이지 않고
    assert flow.observing  # 그 자리에서 다시 본다

    flow.beacon_seen(2.0, 4.0)  # 또 보인다 → 진짜 빛

    assert flow.stage is OwnerStage.APPROACH
    assert run_actions(flow, 5.0) == [
        Action(ActionKind.ARM_POSE, CARRY_POSE),
        Action(ActionKind.CAR_APPROACH),
    ]


def test_beacon_straight_ahead_seen_only_once_is_a_false_alarm():
    # 2026-12-07 실물: 창문·전등 쪽 깜빡임을 정면에서 한 번 보고 바로 다가갔다
    flow = started()
    run_actions(flow)
    flow.beacon_seen(-3.6, 2.0)

    flow.beacon_seen(None, 4.0)  # 다시 보니 없다

    assert flow.stage is OwnerStage.SCAN
    assert not flow.by_beacon
    assert run_actions(flow, 5.0) == [Action(ActionKind.ARM_PAN, 60.0)]  # 남은 곳을 계속 본다


def test_beacon_ahead_but_far_off_turns_without_pan():
    flow = started()
    run_actions(flow)

    flow.beacon_seen(20.0, 2.0)

    assert run_actions(flow, 3.0) == [Action(ActionKind.CAR_TURN, 20.0)]
    assert flow.stage is OwnerStage.VERIFY


def test_check_time_during_recheck():
    flow = started(OwnerFindConfig(max_run_s=10.0, pans_deg=THREE_PANS))
    run_actions(flow)
    flow.beacon_seen(20.0, 2.0)

    assert flow.check_time(10.0) is OwnerStage.DONE
    assert flow.result.reason == "time_limit"


def test_scan_order_centers_pan_before_car_turn():
    # 기본: 받침 0 → +30 → +60 → -30 → -60° (60°만 보면 30° 언저리가 사각지대, 2026-12-14)
    flow = started(OwnerFindConfig())
    seen = []
    run_actions(flow)
    for k in range(6):
        seen.append(flow.view)
        flow.beacon_seen(None, float(k))
        moves = run_actions(flow, float(k))
        if k == 4:  # -60°를 본 뒤 차를 돌린다
            assert moves == [Action(ActionKind.ARM_PAN, 0.0), Action(ActionKind.CAR_TURN, 120.0)]
    seen.append(flow.view)

    assert [(v.car_heading_deg, v.pan_deg) for v in seen] == [
        (0.0, 0.0),
        (0.0, 30.0),
        (0.0, 60.0),
        (0.0, -30.0),
        (0.0, -60.0),
        (120.0, 0.0),
        (120.0, 30.0),
    ]


def test_no_beacon_falls_back_to_nearest_person():
    flow = started()
    run_actions(flow)
    for k in range(len(OwnerFindConfig(pans_deg=THREE_PANS).views())):
        flow.beacon_seen(None, float(k))
        if flow.stage is OwnerStage.SCAN:
            run_actions(flow, float(k))

    assert flow.stage is OwnerStage.APPROACH
    assert run_actions(flow, 7.0) == [
        Action(ActionKind.ARM_POSE, CARRY_POSE),
        Action(ActionKind.CAR_APPROACH),
    ]
    assert flow.result.found
    assert flow.result.reason == "nearest_person"
    assert not flow.result.by_beacon


def test_no_beacon_without_fallback_is_not_found():
    flow = started(OwnerFindConfig(fallback_to_person=False, car_turns=0, pans_deg=THREE_PANS))
    run_actions(flow)
    for k in range(3):
        flow.beacon_seen(None, float(k))
        run_actions(flow, float(k))

    assert flow.stage is OwnerStage.DONE
    assert flow.result.reason == "not_found"
    assert flow.finish_actions() == [Action(ActionKind.ARM_POSE, CARRY_POSE)]


def test_no_beacon_without_fallback_goes_to_nobody():
    """fallback을 끄면(이리 와) 빛을 못 찾았을 때 아무에게도 안 간다 (2026-12-10 사용자 결정)."""
    flow = started(OwnerFindConfig(car_turns=0, fallback_to_person=False, pans_deg=THREE_PANS))
    run_actions(flow)
    for k in range(3):
        flow.beacon_seen(None, float(k))
        assert ActionKind.CAR_APPROACH not in [a.kind for a in run_actions(flow, float(k))]

    assert flow.stage is OwnerStage.DONE
    assert flow.result == OwnerFindResult(False, "not_found")


def test_rest_pose_is_used_before_approach_and_at_the_end():
    """이리 와는 물건이 없으니 carry 대신 접고(fold) 다가간다."""
    flow = started(OwnerFindConfig(car_turns=0, pans_deg=(0.0,), rest_pose="fold"))
    run_actions(flow)
    flow.beacon_seen(2.0, 2.0)  # 정면이라 돌지 않고 그 자리에서 다시 본다
    flow.beacon_seen(1.0, 4.0)

    assert run_actions(flow, 5.0) == [
        Action(ActionKind.ARM_POSE, "fold"),
        Action(ActionKind.CAR_APPROACH),
    ]
    assert flow.result.reason == "beacon"
    assert flow.finish_actions() == [Action(ActionKind.ARM_POSE, "fold")]


def test_arm_up_approach_keeps_the_arm_raised_until_the_end():
    """이리 와: 팔을 든 채 손목 카메라로 보며 다가가고, 끝나면 접는다 (2026-12-10)."""
    cfg = OwnerFindConfig(car_turns=0, pans_deg=(0.0,), rest_pose="fold", approach_arm_up=True)
    flow = started(cfg)
    run_actions(flow)
    flow.beacon_seen(2.0, 2.0)
    flow.beacon_seen(1.0, 4.0)

    assert run_actions(flow, 5.0) == [Action(ActionKind.CAR_APPROACH)]
    assert flow.result.reason == "beacon"
    assert flow.finish_actions() == [Action(ActionKind.ARM_POSE, "fold")]


def test_empty_rest_pose_is_rejected():
    with pytest.raises(ValueError):
        OwnerFindConfig(rest_pose="")


def test_approach_failure_ends_cannot_reach():
    flow = started()
    run_actions(flow)
    flow.beacon_seen(0.0, 2.0)
    flow.action_done(3.0)  # carry 자세

    flow.action_failed()

    assert flow.result.reason == "cannot_reach"
    assert not flow.result.found


def test_time_limit():
    flow = started(OwnerFindConfig(max_run_s=10.0, pans_deg=THREE_PANS))
    run_actions(flow)

    flow.beacon_seen(None, 10.0)

    assert flow.result.reason == "time_limit"
    assert flow.check_time(11.0) is OwnerStage.DONE


def test_check_time_during_approach():
    flow = started(OwnerFindConfig(max_run_s=10.0, pans_deg=THREE_PANS))
    run_actions(flow)
    flow.beacon_seen(0.0, 2.0)

    assert flow.check_time(10.0) is OwnerStage.DONE
    assert flow.result.reason == "time_limit"


def test_stop_drops_everything():
    flow = started()

    flow.stop()

    assert flow.stage is OwnerStage.STOPPED
    assert flow.next_action() is None
    assert flow.finish_actions() == []
    assert flow.beacon_seen(0.0, 1.0) is OwnerStage.STOPPED


def test_beacon_result_ignored_while_moving():
    flow = started()

    flow.beacon_seen(20.0, 0.0)  # 아직 팔을 드는 중

    assert flow.stage is OwnerStage.SCAN
    assert flow.next_action() == Action(ActionKind.ARM_POSE, "high_wide")


def test_bad_settings():
    with pytest.raises(ValueError):
        OwnerFindConfig(pans_deg=())
    with pytest.raises(ValueError):
        OwnerFindConfig(observe_s=0)
    with pytest.raises(ValueError):
        OwnerFindConfig(min_turn_deg=-1)
    with pytest.raises(ValueError):
        OwnerFindConfig(max_rechecks=-1)


def test_at_home_only_the_front_is_searched_without_turning_the_car():
    views = config_for_place(docked=True).views()
    assert [v.pan_deg for v in views] == [0.0, 30.0, 60.0, -30.0, -60.0]
    assert {v.car_heading_deg for v in views} == {0.0}


def test_away_from_home_all_three_directions_are_searched():
    views = config_for_place(docked=False).views()
    assert {v.car_heading_deg for v in views} == {0.0, 120.0, 240.0}
    assert len(views) == 15


def test_place_keeps_the_other_settings():
    base = OwnerFindConfig(max_rechecks=0, observe_s=2.0)
    home = config_for_place(docked=True, base=base)
    assert home.car_turns == 0 and home.max_rechecks == 0 and home.observe_s == 2.0
