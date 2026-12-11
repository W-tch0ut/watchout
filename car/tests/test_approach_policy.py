"""approach_policy 테스트. 가짜 사람 후보와 장애물 거리로 다가가기 판단을 확인한다."""

import math

import pytest

from car.approach_policy import (
    CAR_NODE_LINEAR_MPS,
    DEFAULT_MAX_ANGULAR_RADPS,
    DEFAULT_MAX_LINEAR_MPS,
    ApproachConfig,
    ApproachState,
    NearestPersonSelector,
    OwnerLockSelector,
    PersonApproach,
    finish_status,
)
from car.obstacle_sensor import ObstacleReading, OverheadSighting
from car.person_detector import PersonBox
from car.person_target import PersonTarget
from car.sidestep import DEFAULT_MAX_SHIFT_M, DEFAULT_SIDE_SPEED_MPS

NOW = 10.0
BOX = PersonBox(x0=300, y0=0, x1=340, y1=200, score=0.9)


def person(distance_m, bearing_deg=0.0, stamp=NOW, height=200.0):
    box = PersonBox(x0=300, y0=0, x1=340, y1=height, score=0.9)
    return PersonTarget(
        bearing_rad=math.radians(bearing_deg), distance_m=distance_m, box=box, stamp=stamp
    )


def obstacle(center_m=None, stamp=NOW, left_m=None, right_m=None):
    return ObstacleReading(
        stamp=stamp, left_m=left_m, center_m=center_m, right_m=right_m, unknown_ratio=0.99
    )


def started(**config) -> PersonApproach:
    approach = PersonApproach(ApproachConfig(**config))
    approach.start(NOW)
    return approach


def test_does_not_move_before_start():
    command = PersonApproach().update([person(2.0)], obstacle(), NOW)

    assert command.is_stop
    assert command.reason == "idle"


def test_drives_straight_to_far_person():
    command = started().update([person(2.0)], obstacle(2.0), NOW)

    assert command.linear_mps == pytest.approx(DEFAULT_MAX_LINEAR_MPS)
    assert command.angular_radps == 0.0
    assert command.reason == "approach"


def test_slows_down_near_person():
    approach = started()

    far = approach.update([person(0.75)], obstacle(), NOW)  # 0.8m부터 감속
    near = approach.update([person(0.6)], obstacle(), NOW)

    assert 0 < near.linear_mps < far.linear_mps < DEFAULT_MAX_LINEAR_MPS


def test_arrives_and_stays_stopped():
    approach = started()

    arrived = approach.update([person(0.5)], obstacle(0.5), NOW)
    later = approach.update([person(1.5)], obstacle(1.5), NOW + 1)

    assert arrived.is_stop
    assert arrived.reason == "arrived"
    assert later.reason == "arrived"
    assert approach.state is ApproachState.ARRIVED


def test_turns_toward_person_on_the_right():
    command = started().update([person(2.0, bearing_deg=10)], obstacle(), NOW)

    assert command.angular_radps < 0  # 오른쪽(시계 방향)으로 돈다
    assert command.linear_mps > 0


def test_turns_in_place_when_person_is_far_to_the_side():
    command = started().update([person(2.0, bearing_deg=-25)], obstacle(), NOW)

    assert command.linear_mps == 0.0
    assert command.angular_radps > 0  # 왼쪽으로 돈다
    assert command.reason == "turn"


def test_turning_speed_is_limited():
    command = started().update([person(2.0, bearing_deg=-60)], obstacle(), NOW)

    assert command.angular_radps == pytest.approx(DEFAULT_MAX_ANGULAR_RADPS)


def test_small_direction_error_is_ignored():
    command = started().update([person(2.0, bearing_deg=2)], obstacle(), NOW)

    assert command.angular_radps == 0.0


def test_unknown_distance_only_turns():
    command = started().update([person(None, bearing_deg=10)], obstacle(), NOW)

    assert command.linear_mps == 0.0
    assert command.angular_radps < 0
    assert command.reason == "no_distance"


def test_obstacle_close_to_person_stops_forward_motion():
    # 장애물과 사람 거리가 비슷하면 사람 발일 수 있어서 비키지 않는다
    command = started(behind_margin_m=2.0).update([person(2.0, bearing_deg=8)], obstacle(0.35), NOW)

    assert command.linear_mps == 0.0
    assert command.reason == "obstacle"
    assert command.angular_radps != 0.0  # 제자리 방향 맞추기는 한다


def test_stops_everything_without_camera_data():
    command = started().update([person(2.0, bearing_deg=10)], None, NOW)

    assert command.is_stop
    assert command.reason == "no_data"


def test_waits_briefly_then_searches_toward_last_seen_side():
    approach = started()
    approach.update([person(2.0, bearing_deg=10)], obstacle(), NOW)

    waiting = approach.update([], obstacle(stamp=NOW + 0.3), NOW + 0.3)
    searching = approach.update([], obstacle(stamp=NOW + 1.0), NOW + 1.0)

    assert waiting.reason == "wait"
    assert waiting.is_stop
    assert searching.reason == "search"
    assert searching.linear_mps == 0.0
    assert searching.angular_radps < 0  # 마지막으로 본 오른쪽으로 돈다


def test_gives_up_after_search_timeout():
    approach = started(search_timeout_s=5.0)

    command = approach.update([], obstacle(stamp=NOW + 6), NOW + 6)

    assert command.is_stop
    assert command.reason == "lost"
    assert approach.state is ApproachState.LOST


def test_old_person_sightings_are_ignored():
    approach = started()

    command = approach.update([person(2.0, stamp=NOW - 1.0)], obstacle(), NOW + 0.1)

    assert command.reason == "wait"


def test_user_stop_wins():
    approach = started()

    approach.stop()
    command = approach.update([person(2.0)], obstacle(), NOW)

    assert command.is_stop
    assert command.reason == "user_stop"


def test_stops_after_max_run_time():
    approach = started(max_run_s=5.0)

    command = approach.update([person(2.0, stamp=NOW + 6)], obstacle(stamp=NOW + 6), NOW + 6)

    assert command.reason == "time_limit"


def test_nearest_selector_prefers_closest_measured_person():
    selector = NearestPersonSelector()
    far, near, unknown = person(2.0), person(1.0), person(None, height=400)

    assert selector.select([far, unknown, near]) is near


def test_nearest_selector_uses_biggest_box_when_no_distance():
    selector = NearestPersonSelector()
    small, big = person(None, height=100), person(None, height=300)

    assert selector.select([small, big]) is big
    assert selector.select([]) is None


def test_sidesteps_when_person_is_behind_obstacle():
    command = started().update([person(2.0)], obstacle(0.35, right_m=0.3), NOW)

    assert command.reason == "sidestep"
    assert command.side_mps == pytest.approx(DEFAULT_SIDE_SPEED_MPS)  # 오른쪽이 막혀서 왼쪽(+)
    assert command.linear_mps == 0.0
    assert command.angular_radps == 0.0
    assert not command.is_stop


def test_sidesteps_toward_person_when_both_sides_are_open():
    command = started().update([person(2.0, bearing_deg=8)], obstacle(0.35), NOW)

    assert command.side_mps < 0  # 사람이 오른쪽 → 오른쪽(-)으로


def test_finishes_sidestep_even_if_person_is_briefly_lost():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    command = approach.update([], obstacle(0.35, stamp=NOW + 1), NOW + 1)

    assert command.reason == "sidestep"


def test_resumes_approach_after_path_clears():
    approach = started()
    # 30cm 안까지 다가간 장애물: 비키지 않으면 사각지대(blind_spot)로 볼 거리
    approach.update([person(2.0)], obstacle(0.28), NOW)
    approach.update([person(2.0, stamp=NOW + 1)], obstacle(None, stamp=NOW + 1), NOW + 1)

    t = NOW + 2.1  # 앞이 뚫린 뒤 11cm 더 감
    command = approach.update([person(2.0, stamp=t)], obstacle(None, stamp=t), t)

    assert command.reason == "approach"
    assert command.linear_mps > 0
    assert command.side_mps == 0.0


def test_gives_up_when_both_sides_blocked():
    approach = started()

    command = approach.update([person(2.0)], obstacle(0.35, left_m=0.3, right_m=0.4), NOW)

    assert command.is_stop
    assert command.reason == "blocked"
    assert approach.state is ApproachState.BLOCKED


def test_gives_up_when_path_never_clears():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    t = NOW + DEFAULT_MAX_SHIFT_M / DEFAULT_SIDE_SPEED_MPS  # 최대로 비켜도 막힘
    command = approach.update([person(2.0, stamp=t)], obstacle(0.35, stamp=t), t)

    assert command.reason == "blocked"


def test_gives_up_after_too_many_sidesteps():
    approach = started(max_sidesteps=0)

    command = approach.update([person(2.0)], obstacle(0.35), NOW)

    assert command.reason == "blocked"


def test_user_stop_cancels_sidestep():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    approach.stop()
    command = approach.update([person(2.0)], obstacle(0.35), NOW + 0.1)

    assert command.is_stop
    assert command.reason == "user_stop"


def test_sidestep_pauses_without_camera_data():
    approach = started()
    approach.update([person(2.0)], obstacle(0.35), NOW)

    command = approach.update([person(2.0)], None, NOW + 0.1)

    assert command.is_stop
    assert command.reason == "no_data"


def passed_on_right(bearing_deg):
    """오른쪽 45cm에 보이던 장애물이 시야 밖(차 옆)으로 사라진 상태를 만든다."""
    approach = started()
    approach.update([person(2.0)], obstacle(right_m=0.45), NOW)
    t = NOW + 0.5
    command = approach.update([person(2.0, bearing_deg=bearing_deg, stamp=t)], obstacle(stamp=t), t)
    return approach, command


def test_does_not_turn_toward_obstacle_beside_car():
    _, command = passed_on_right(bearing_deg=10)

    assert command.angular_radps == 0.0  # 오른쪽으로 꺾지 않는다
    assert command.linear_mps > 0
    assert command.reason == "approach"


def test_still_turns_away_from_obstacle_beside_car():
    _, command = passed_on_right(bearing_deg=-10)

    assert command.angular_radps > 0  # 왼쪽으로는 꺾는다


def test_passes_by_before_turning_in_place_toward_beside_obstacle():
    _, command = passed_on_right(bearing_deg=30)

    assert command.reason == "pass_by"
    assert command.angular_radps == 0.0
    assert 0 < command.linear_mps < DEFAULT_MAX_LINEAR_MPS


def test_turns_again_after_driving_past_obstacle():
    approach, _ = passed_on_right(bearing_deg=10)

    t = NOW + 6.0  # 0.15m/s로 5.5초 더 감 → 장애물을 지남
    command = approach.update([person(1.2, bearing_deg=10, stamp=t)], obstacle(stamp=t), t)

    assert command.angular_radps < 0


def test_sidestep_avoids_side_with_obstacle_beside_car():
    approach, _ = passed_on_right(bearing_deg=8)

    t = NOW + 0.6  # 사람은 오른쪽이지만 오른쪽 옆에 장애물
    command = approach.update([person(2.0, bearing_deg=8, stamp=t)], obstacle(0.35, stamp=t), t)

    assert command.reason == "sidestep"
    assert command.side_mps > 0  # 왼쪽으로


def test_search_does_not_spin_toward_beside_obstacle():
    approach, _ = passed_on_right(bearing_deg=10)

    t = NOW + 1.5
    command = approach.update([], obstacle(stamp=t), t)

    assert command.reason == "search"
    assert command.angular_radps == 0.0


def test_arrives_when_person_is_lost_right_in_front():
    approach = started()
    approach.update([person(0.65)], obstacle(0.62), NOW)

    t = NOW + 0.2  # 다리만 보여 사람 인식이 끊김
    command = approach.update([], obstacle(0.60, stamp=t), t)

    assert command.reason == "arrived"
    assert approach.state is ApproachState.ARRIVED


def test_does_not_arrive_when_person_was_far():
    approach = started()
    approach.update([person(1.5)], obstacle(), NOW)

    t = NOW + 0.2
    command = approach.update([], obstacle(0.60, stamp=t), t)

    assert command.reason == "wait"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"close_arrive_m": 0.4},  # 도착 거리(0.5)보다 짧으면 안 된다
        {"behind_margin_m": -0.1},
        {"max_sidesteps": -1},
        {"arrive_distance_m": 1.0, "slow_distance_m": 1.0},
        {"max_linear_mps": 0.6},  # 상한 0.5
        {"max_angular_radps": 1.0},
        {"search_angular_radps": 0.6, "max_angular_radps": 0.5},
        {"aligned_rad": 0.5, "turn_in_place_rad": 0.3},
        {"lost_wait_s": 5.0, "search_timeout_s": 5.0},
        {"turn_gain": 0.0},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        ApproachConfig(**kwargs)


def test_remembers_shelf_at_arm_height_and_sidesteps_before_it():
    # 1m 앞, 30cm 높이에 판이 걸린 선반: 0.5m보다 가까우면 시야 위로 사라진다 (#104)
    approach = started()
    traveled, t = 0.0, NOW
    for _ in range(100):
        remaining = 1.0 - traveled
        if remaining > 0.5:  # 보이는 동안만 카메라가 알려 준다
            sighting = OverheadSighting(
                distance_m=remaining, left_m=0.3, right_m=-0.3, visible_beyond_m=0.5
            )
            reading = ObstacleReading(
                stamp=t,
                left_m=None,
                center_m=remaining,
                right_m=None,
                unknown_ratio=0.9,
                overhead=sighting,
            )
        else:
            reading = obstacle(stamp=t)  # 사라져서 길이 비어 보임
        command = approach.update([person(3.0 - traveled, stamp=t)], reading, t)
        if command.reason == "sidestep":
            break
        traveled += command.linear_mps * 0.1
        t += 0.1

    assert command.reason == "sidestep"
    assert 1.0 - traveled >= 0.35  # 멈춤 거리(0.40m) 근처에서 멈추고 비킨다


def test_car_node_speed_is_allowed_limit():
    """차 노드 이리 와는 상한(0.5m/s)으로 간다 (2026-12-08). 설정이 받아들여야 한다."""
    approach = started(max_linear_mps=CAR_NODE_LINEAR_MPS)
    command = approach.update([person(2.0)], obstacle(), NOW)
    assert command.linear_mps == pytest.approx(0.50)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (ApproachState.ARRIVED, "arrived"),
        (ApproachState.BLOCKED, "stopped"),
        (ApproachState.LOST, "idle"),
        (ApproachState.TIME_LIMIT, "idle"),
        (ApproachState.USER_STOP, "idle"),
    ],
)
def test_finish_status_maps_to_phone_state(state, expected):
    phone_state, msg = finish_status(state)
    assert phone_state == expected
    assert msg


def test_far_person_without_distance_drives_when_allowed():
    """깊이는 약 2m 안만 잰다. 차 노드는 거리 모르는 먼 사람에게도 곧장 간다 (2026-12-08)."""
    approach = started(drive_without_distance=True, max_linear_mps=CAR_NODE_LINEAR_MPS)
    command = approach.update([person(None, bearing_deg=2)], obstacle(), NOW)

    assert command.linear_mps == pytest.approx(0.50)
    assert command.reason == "far"


def test_far_person_without_distance_still_stops_for_obstacle():
    approach = started(drive_without_distance=True)
    command = approach.update([person(None)], obstacle(center_m=0.30), NOW)

    assert command.linear_mps == 0.0


def test_far_person_turns_in_place_first_when_off_to_the_side():
    approach = started(drive_without_distance=True)
    command = approach.update([person(None, bearing_deg=40)], obstacle(), NOW)

    assert command.linear_mps == 0.0
    assert command.angular_radps < 0


def test_keeps_going_straight_when_person_is_lost_briefly():
    """빛으로 방향을 맞춘 뒤 사람을 놓쳐도 잠깐은 곧장 간다 (앉은 사람, 2026-12-08)."""
    approach = started(keep_going_s=4.0)
    approach.update([person(1.8, bearing_deg=10)], obstacle(), NOW)
    command = approach.update([], obstacle(stamp=NOW + 2.0), NOW + 2.0)

    assert command.reason == "keep_going"
    assert command.linear_mps == pytest.approx(DEFAULT_MAX_LINEAR_MPS)
    assert command.angular_radps == 0.0


def test_keep_going_arrives_when_person_was_seen_close():
    # 사람을 가까이(0.70m 안)에서 봤다가 다리만 보여 놓쳤으면 도착이다 (#97)
    approach = started(keep_going_s=4.0)
    approach.update([person(0.65)], obstacle(0.65), NOW)
    command = approach.update([], obstacle(center_m=0.60, stamp=NOW + 0.3), NOW + 0.3)

    assert command.is_stop
    assert approach.state is ApproachState.ARRIVED


def test_keep_going_does_not_arrive_at_an_obstacle_far_from_the_person():
    """사람을 1.7m에서 놓친 뒤 앞 0.65m에 보인 것은 사람이 아니다: 도착이 아니라 장애물.

    2026-12-09 실물: 이 규칙 때문에 앉은 사람에게서 약 1.1m 떨어져 '도착'으로 섰다.
    """
    approach = started(keep_going_s=4.0)
    approach.update([person(1.71)], obstacle(), NOW)
    command = approach.update([], obstacle(center_m=0.65, stamp=NOW + 0.6), NOW + 0.6)

    assert approach.state is not ApproachState.ARRIVED
    assert 0.0 < command.linear_mps < DEFAULT_MAX_LINEAR_MPS  # 장애물 앞이라 느리게


def test_keep_going_stops_at_an_obstacle_without_arriving():
    approach = started(keep_going_s=4.0)
    approach.update([person(1.71)], obstacle(), NOW)
    command = approach.update([], obstacle(center_m=0.35, stamp=NOW + 0.6), NOW + 0.6)

    assert command.linear_mps == 0.0
    assert approach.state is not ApproachState.ARRIVED


def test_keep_going_searches_after_time_is_up():
    approach = started(keep_going_s=4.0)
    approach.update([person(1.8)], obstacle(), NOW)
    command = approach.update([], obstacle(stamp=NOW + 5.0), NOW + 5.0)

    assert command.reason == "search"


def test_keep_going_still_obeys_obstacle_slowdown():
    approach = started(keep_going_s=4.0, close_arrive_m=0.50)
    approach.update([person(1.8)], obstacle(), NOW)
    command = approach.update([], obstacle(center_m=0.60, stamp=NOW + 1.0), NOW + 1.0)

    assert 0.0 < command.linear_mps < DEFAULT_MAX_LINEAR_MPS


def test_does_not_keep_going_before_seeing_anyone():
    """한 번도 못 본 사람은 '놓친' 것이 아니다: 곧장 가지 않고 기다렸다 찾는다.

    2026-12-09 실물: 이리 와 직후 사람이 아직 안 잡혔는데 곧장 앞으로 가 가구 쪽으로 돌진함.
    """
    approach = started(keep_going_s=4.0)
    command = approach.update([], obstacle(stamp=NOW + 0.2), NOW + 0.2)

    assert command.is_stop
    assert command.reason == "wait"


def test_close_front_is_not_arrival_before_seeing_anyone():
    # 앞 가구가 0.65m에 있어도 사람을 본 적이 없으면 도착이 아니다
    approach = started(keep_going_s=4.0)
    command = approach.update([], obstacle(center_m=0.65, stamp=NOW + 1.0), NOW + 1.0)

    assert approach.state is not ApproachState.ARRIVED
    assert command.linear_mps == 0.0


# --- 주인 한 사람만 따라가기 (OwnerLockSelector) ---
# 2026-12-09 실물: 빛으로 주인 쪽을 보고 다가가는데, 더 가까이 지나가던 사람을 따라가 긴급 정지.


def test_owner_lock_ignores_people_off_to_the_side_at_start():
    selector = OwnerLockSelector()
    side = person(1.0, bearing_deg=30)
    front = person(2.5, bearing_deg=-4)

    assert selector.select([side, front]) is front


def test_owner_lock_waits_when_nobody_is_in_front_at_start():
    assert OwnerLockSelector().select([person(1.0, bearing_deg=30)]) is None


def test_owner_lock_keeps_the_owner_when_a_closer_person_walks_by():
    selector = OwnerLockSelector()
    owner = person(1.7, bearing_deg=3)
    selector.select([owner])
    owner_now = person(1.6, bearing_deg=4)
    passer = person(0.9, bearing_deg=-20)

    assert selector.select([passer, owner_now]) is owner_now


def test_owner_lock_follows_the_owner_moving_a_little():
    selector = OwnerLockSelector()
    selector.select([person(2.0, bearing_deg=2)])
    moved = person(1.9, bearing_deg=9)

    assert selector.select([moved]) is moved


def test_owner_lock_does_not_jump_to_someone_far_in_distance():
    # 같은 방향이라도 거리가 크게 다르면 다른 사람이다 (주인 뒤를 지나가는 사람)
    selector = OwnerLockSelector()
    selector.select([person(1.5, bearing_deg=0)])

    assert selector.select([person(3.2, bearing_deg=1)]) is None


def test_owner_lock_widens_the_gate_while_the_owner_is_lost():
    # 차가 돌며 찾는 동안 주인 방향이 바뀌므로, 놓친 사진이 이어질수록 조금 넓게 본다
    selector = OwnerLockSelector()
    selector.select([person(1.5, bearing_deg=0)])
    for _ in range(4):
        assert selector.select([]) is None
    back = person(1.5, bearing_deg=25)

    assert selector.select([back]) is back


def test_owner_lock_starts_fresh_after_reset():
    selector = OwnerLockSelector()
    selector.select([person(1.5, bearing_deg=0)])
    selector.reset()
    other = person(3.0, bearing_deg=-10)

    assert selector.select([other]) is other


def test_approach_turns_toward_owner_not_the_closer_passer_by():
    approach = PersonApproach(ApproachConfig(), selector=OwnerLockSelector())
    approach.start(NOW)
    approach.update([person(2.0, bearing_deg=2)], obstacle(), NOW)
    passer = person(0.9, bearing_deg=-30, stamp=NOW + 0.1)
    owner = person(1.95, bearing_deg=2, stamp=NOW + 0.1)
    command = approach.update([passer, owner], obstacle(stamp=NOW + 0.1), NOW + 0.1)

    assert command.reason == "approach"
    assert command.linear_mps > 0


def test_start_forgets_the_previous_owner():
    selector = OwnerLockSelector()
    approach = PersonApproach(ApproachConfig(), selector=selector)
    approach.start(NOW)
    approach.update([person(2.0, bearing_deg=2)], obstacle(), NOW)
    approach.start(NOW + 1.0)
    other = person(3.0, bearing_deg=-12, stamp=NOW + 1.0)

    assert selector.select([other]) is other


def test_sidestep_pauses_while_depth_is_missing():
    # 비키는 중 거리 정보가 끊기면 서 있고, 다시 오면 남은 거리를 마저 비킨다
    approach = PersonApproach(ApproachConfig())
    approach.start(NOW)
    owner = person(1.3, bearing_deg=0)
    furniture = obstacle(center_m=0.35)
    first = approach.update([owner], furniture, NOW)
    assert first.reason == "sidestep"

    stale = approach.update([owner], obstacle(center_m=0.35, stamp=NOW), NOW + 3.0)
    assert stale.reason == "no_data"
    back = approach.update(
        [person(1.3, bearing_deg=0, stamp=NOW + 3.1)],
        obstacle(center_m=0.35, stamp=NOW + 3.1),
        NOW + 3.1,
    )
    assert back.reason == "sidestep"


def test_keeps_approaching_when_front_clears_but_side_gets_tight():
    # 2026-12-09 실물: 물건을 비켜 앞이 뚫렸는데 옆이 좁아져 "막힘"으로 섰다 → 이제 다시 다가간다
    approach = PersonApproach(ApproachConfig())
    approach.start(NOW)
    owner = person(1.3, bearing_deg=5)  # 사람 방향 +는 오른쪽 → 오른쪽으로 비킨다
    first = approach.update([owner], obstacle(center_m=0.35), NOW)
    assert first.reason == "sidestep"

    later = NOW + 0.5
    command = approach.update(
        [person(1.3, bearing_deg=5, stamp=later)],
        obstacle(center_m=None, right_m=0.4, stamp=later),
        later,
    )

    assert approach.state is ApproachState.DRIVING
    assert command.reason != "sidestep"
    assert command.linear_mps > 0
