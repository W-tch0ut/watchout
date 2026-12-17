import pytest

from car.front_solid import FrontSolid
from car.obstacle_sensor import ObstacleReading, OverheadSighting
from car.owner_approach import (
    OwnerApproach,
    OwnerApproachConfig,
    OwnerApproachState,
    Sighting,
    finish_status,
    overlap,
)

# 화면 640×480. 가운데 x=320.
FAR_OWNER = (290.0, 150.0, 350.0, 330.0)  # 높이 180 (화면 37%), 가운데
CLOSE_OWNER = (240.0, 40.0, 400.0, 470.0)  # 높이 430 (화면 90%), 가운데
SIDE_PERSON = (500.0, 150.0, 560.0, 330.0)  # 오른쪽 약 22°


PERSON_FRONT = FrontSolid(near=200, behind=20)  # 앞을 막은 것이 사람 다리
# 앞을 막은 낮은 물건 (꼭대기 10cm: 상자·신발). 사람인지는 높이만 본다 (2026-12-11 사용자 결정)
LOW_FRONT = FrontSolid(near=200, behind=20, top_m=0.10)
TAPE_FRONT = FrontSolid(near=1408, behind=0, top_m=0.06)  # 바닥의 줄자 (2026-12-11 실물)


def clear(now, center=None, overhead=None, left=None, right=None):
    return ObstacleReading(now, left, center, right, 0.0, overhead)


def started(now=0.0, **kw):
    flow = OwnerApproach(OwnerApproachConfig(**kw) if kw else None)
    flow.start(now)
    return flow


def test_drives_slowly_toward_the_person_in_the_middle():
    flow = started()

    cmd = flow.update(Sighting([SIDE_PERSON, FAR_OWNER], 0.1), clear(0.1), 0.1)

    assert cmd.reason == "approach"
    assert 0 < cmd.linear_mps <= 0.15  # 부드럽게 출발해 0.15까지 올린다
    assert cmd.angular_radps == 0.0
    assert flow.owner_box == FAR_OWNER
    assert drive_for(flow, 1.0, start=0.2)[-1].linear_mps == pytest.approx(0.15)


def test_does_not_lock_on_someone_off_to_the_side():
    flow = started()

    cmd = flow.update(Sighting([SIDE_PERSON], 0.1), clear(0.1), 0.1)

    assert cmd.is_stop and cmd.reason == "wait"
    assert flow.owner_box is None
    flow.update(Sighting([SIDE_PERSON], 1.6), clear(1.6), 1.6)
    assert flow.state is OwnerApproachState.LOST


def test_keeps_following_the_same_person_when_another_comes_into_view():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1)
    moved = (270.0, 150.0, 330.0, 330.0)  # 주인이 조금 왼쪽으로 (겹침)
    stranger = (380.0, 140.0, 440.0, 340.0)  # 다른 사람이 바로 옆에 (겹침 없음)

    flow.update(Sighting([stranger, moved], 0.2), clear(0.2), 0.2)

    assert flow.owner_box == moved


def test_without_overlap_follows_the_nearest_person_within_jump():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1)
    far_away = (20.0, 150.0, 80.0, 330.0)
    near_jump = (360.0, 150.0, 420.0, 330.0)  # 가운데 70px 옆

    flow.update(Sighting([far_away, near_jump], 0.2), clear(0.2), 0.2)

    assert flow.owner_box == near_jump


def test_person_jumping_far_is_not_the_owner():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1)

    cmd = flow.update(Sighting([(20.0, 150.0, 80.0, 330.0)], 0.2), clear(0.2), 0.2)

    assert cmd.reason == "coast"  # 주인을 잠깐 못 본 것으로 친다 (다른 사람에게 가지 않음)
    assert cmd.angular_radps == 0.0
    assert flow.owner_box == FAR_OWNER


def drive_for(flow, seconds, start=0.1, dt=0.1, box=FAR_OWNER, miss_every=None):
    """dt마다 사진을 넣는다. miss_every=2면 두 장 중 한 장은 사람을 못 찾은 사진."""
    cmds = []
    n = 0
    now = start
    while now < start + seconds - 1e-9:
        missed = miss_every is not None and n % miss_every == 1
        cmds.append(flow.update(Sighting([] if missed else [box], now), clear(now), now))
        n += 1
        now += dt
    return cmds


def test_brief_misses_do_not_stop_the_car():
    """2026-12-11 실물: 손목 사진 두 장 중 한 장꼴로 사람을 놓쳐 그때마다 서서 깔짝거렸다."""
    flow = started()

    cmds = drive_for(flow, 3.0, miss_every=2)

    assert not any(c.is_stop for c in cmds[1:])
    assert {c.reason for c in cmds} <= {"approach", "coast"}
    assert cmds[-1].linear_mps == pytest.approx(0.15)


def test_coasting_goes_straight_without_turning():
    flow = started()
    left = (240.0, 150.0, 300.0, 330.0)  # 왼쪽 약 5°
    flow.update(Sighting([left], 0.1), clear(0.1), 0.1)

    cmd = flow.update(Sighting([], 0.2), clear(0.2), 0.2)

    assert cmd.reason == "coast"
    assert cmd.linear_mps > 0
    assert cmd.angular_radps == 0.0


def test_miss_longer_than_grace_waits():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1)

    assert flow.update(Sighting([], 0.4), clear(0.4), 0.4).reason == "coast"
    assert flow.update(Sighting([], 0.9), clear(0.9), 0.9).reason == "coast"  # 0.8초
    cmd = flow.update(Sighting([], 1.2), clear(1.2), 1.2)  # 1.1초 못 봄

    assert cmd.is_stop and cmd.reason == "wait"


def test_coasting_still_arrives_or_stops_at_a_close_front():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1), 0.1)

    cmd = flow.update(Sighting([], 0.2), clear(0.2, center=0.45), 0.2, PERSON_FRONT)

    assert cmd.is_stop
    assert flow.state is OwnerApproachState.ARRIVED


def test_starts_smoothly_but_stops_at_once():
    """팔을 든 채 0 → 0.15m/s로 한 번에 가면 팔이 휘청거린다: 약 0.5초에 걸쳐 올린다."""
    flow = started()

    cmds = drive_for(flow, 0.8)

    speeds = [c.linear_mps for c in cmds]
    assert speeds[0] < 0.15
    assert speeds == sorted(speeds)
    assert speeds[4] == pytest.approx(0.15)  # 0.5초 뒤
    for i, x0 in enumerate((200.0, 100.0, 0.0)):  # 같은 주인이 왼쪽으로 옮겨 약 30° → 제자리 회전
        t = 0.9 + 0.1 * i
        cmd = flow.update(Sighting([(x0, 150.0, x0 + 60.0, 330.0)], t), clear(t), t)
    assert cmd.reason == "turn"
    assert cmd.linear_mps == 0.0


def test_turns_in_place_when_owner_is_off_center():
    flow = started()
    flow.update(Sighting([(200.0, 150.0, 260.0, 330.0)], 0.1), clear(0.1), 0.1)  # 왼쪽 9.3°
    flow.update(Sighting([(100.0, 150.0, 160.0, 330.0)], 0.2), clear(0.2), 0.2)  # 19.6°

    cmd = flow.update(Sighting([(0.0, 150.0, 60.0, 330.0)], 0.3), clear(0.3), 0.3)  # 29.9°

    assert cmd.reason == "turn"
    assert cmd.linear_mps == 0.0
    assert cmd.angular_radps > 0  # 왼쪽으로


def test_moderate_offset_steers_while_driving():
    """2026-12-16: 10°만 틀어져도 서서 돌아 멈췄다 갔다 했다 → 25° 안은 가면서 맞춘다."""
    flow = started()
    flow.update(Sighting([(200.0, 150.0, 260.0, 330.0)], 0.1), clear(0.1), 0.1)  # 왼쪽 9.3°
    left18 = (120.0, 150.0, 180.0, 330.0)  # 같은 주인이 왼쪽 약 17.5°

    cmd = flow.update(Sighting([left18], 0.2), clear(0.2), 0.2)

    assert cmd.reason == "approach"
    assert cmd.linear_mps > 0
    assert cmd.angular_radps > 0  # 가면서 왼쪽으로


def test_small_offset_corrects_while_driving():
    flow = started()

    cmd = flow.update(Sighting([(240.0, 150.0, 300.0, 330.0)], 0.1), clear(0.1), 0.1)  # 왼쪽 ~5°

    assert cmd.linear_mps > 0
    assert cmd.angular_radps > 0


def test_arrives_when_front_is_close_owner_looks_big_and_front_is_a_person():
    flow = started()

    cmd = flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, PERSON_FRONT)

    assert cmd.is_stop
    assert flow.state is OwnerApproachState.ARRIVED


def test_low_object_in_front_of_big_owner_steps_aside():
    # 2026-12-10 실물: 물건 바로 뒤에 앉은 주인이 크게(78%) 보여 물건 앞에서 "도착"했다
    flow = started()

    cmd = flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, LOW_FRONT)

    assert flow.state is OwnerApproachState.SIDESTEP
    assert cmd.reason == "sidestep"
    assert cmd.linear_mps == 0.0 and cmd.angular_radps == 0.0
    assert cmd.side_mps == pytest.approx(0.10)  # 팔을 든 채라 천천히, 왼쪽(+) 먼저


def test_low_object_in_front_of_big_owner_is_not_arrival():
    """2026-12-11 실물: 주인이 2m 뒤에 있는데 바닥의 줄자 앞 0.49m에서 도착했다."""
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1), 0.1)

    cmd = flow.update(Sighting([CLOSE_OWNER], 0.2), clear(0.2, center=0.49), 0.2, TAPE_FRONT)

    assert flow.state is not OwnerApproachState.ARRIVED
    assert cmd.reason == "sidestep" or flow.state is OwnerApproachState.BLOCKED
    assert not flow.front_is_person()


def test_unknown_front_is_not_treated_as_a_person():
    flow = started()

    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, None)
    assert flow.state is OwnerApproachState.SIDESTEP

    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, FrontSolid(3, 2))
    assert flow.state is OwnerApproachState.SIDESTEP


def test_small_owner_behind_close_obstacle_steps_aside_toward_owner_side():
    flow = started()
    right_owner = (330.0, 150.0, 390.0, 330.0)  # 조금 오른쪽

    cmd = flow.update(Sighting([right_owner], 0.1), clear(0.1, center=0.45), 0.1, PERSON_FRONT)

    assert flow.state is OwnerApproachState.SIDESTEP
    assert cmd.side_mps < 0  # 오른쪽


def test_steps_aside_then_drives_on_when_front_clears():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, LOW_FRONT)
    t = 0.2
    while flow.state is OwnerApproachState.SIDESTEP and t < 10:
        center = 0.48 if t < 2.0 else None  # 약 0.19m 비킨 뒤 앞이 뚫림
        cmd = flow.update(Sighting([CLOSE_OWNER], t), clear(t, center=center), t)
        t += 0.1

    assert flow.state is OwnerApproachState.DRIVING
    assert cmd.reason == "approach"
    assert cmd.linear_mps > 0


def test_blocked_when_it_cannot_step_aside():
    flow = started()

    flow.update(
        Sighting([CLOSE_OWNER], 0.1),
        clear(0.1, center=0.45, left=0.3, right=0.3),
        0.1,
        LOW_FRONT,
    )

    assert flow.state is OwnerApproachState.BLOCKED
    assert finish_status(flow.state) == ("stopped", "앞이 막혀 주인한테 못 갔어요")


def test_blocked_when_still_blocked_after_max_shift():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.45), 0.1, LOW_FRONT)
    t = 0.2
    while not flow.finished and t < 20:
        flow.update(Sighting([CLOSE_OWNER], t), clear(t, center=0.45), t, LOW_FRONT)
        t += 0.1

    assert flow.state is OwnerApproachState.BLOCKED
    assert t == pytest.approx(5.2, abs=0.15)  # 0.10m/s로 0.50m


def test_gives_up_after_max_sidesteps():
    flow = started(max_sidesteps=1)
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, LOW_FRONT)
    t = 0.2
    while flow.state is OwnerApproachState.SIDESTEP:
        flow.update(Sighting([CLOSE_OWNER], t), clear(t, center=None), t)
        t += 0.1
    assert flow.state is OwnerApproachState.DRIVING

    flow.update(Sighting([CLOSE_OWNER], t), clear(t, center=0.48), t, LOW_FRONT)

    assert flow.state is OwnerApproachState.BLOCKED


def test_sidestep_waits_without_obstacle_data():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, LOW_FRONT)

    cmd = flow.update(Sighting([CLOSE_OWNER], 0.2), None, 0.2)

    assert cmd.is_stop and cmd.reason == "no_data"
    assert flow.state is OwnerApproachState.SIDESTEP


def test_overhead_obstacle_blocks():
    flow = started()

    flow.update(
        Sighting([FAR_OWNER], 0.1), clear(0.1, overhead=OverheadSighting(0.35, 0.1, -0.1, 2.0)), 0.1
    )

    assert flow.state is OwnerApproachState.BLOCKED


def test_waits_without_obstacle_data():
    flow = started()

    cmd = flow.update(Sighting([FAR_OWNER], 0.1), None, 0.1)

    assert cmd.is_stop and cmd.reason == "no_data"
    assert flow.state is OwnerApproachState.DRIVING


def test_old_sighting_counts_as_not_seen():
    flow = started()

    cmd = flow.update(Sighting([FAR_OWNER], 0.0), clear(1.0), 1.0)

    assert cmd.reason == "wait"


def test_lost_close_owner_with_near_person_front_is_arrival():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.9), 0.1)

    flow.update(Sighting([], 1.7), clear(1.7, center=0.6), 1.7, PERSON_FRONT)

    assert flow.state is OwnerApproachState.ARRIVED


def test_lost_close_owner_behind_low_object_is_lost_not_arrival():
    flow = started()
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.9), 0.1)

    flow.update(Sighting([], 1.7), clear(1.7, center=0.6), 1.7, LOW_FRONT)

    assert flow.state is OwnerApproachState.LOST


def test_lost_far_owner_is_lost():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1)

    flow.update(Sighting([], 1.7), clear(1.7, center=0.6), 1.7)

    assert flow.state is OwnerApproachState.LOST


def test_distance_and_time_limits():
    flow = started(max_distance_m=0.3)
    t = 0.1
    while not flow.finished:
        flow.update(Sighting([FAR_OWNER], t), clear(t), t)
        t += 0.1
    assert flow.state is OwnerApproachState.DISTANCE_LIMIT
    assert flow.driven_m >= 0.3

    flow = started()
    flow.update(Sighting([FAR_OWNER], 60.0), clear(60.0), 60.0)
    assert flow.state is OwnerApproachState.TIME_LIMIT


def test_stop_finishes_and_ignores_more_updates():
    flow = started()

    assert flow.stop().is_stop
    assert flow.state is OwnerApproachState.STOPPED
    assert flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1), 0.1).is_stop


def test_overlap():
    assert overlap((0, 0, 10, 10), (0, 0, 10, 10)) == pytest.approx(1.0)
    assert overlap((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(1 / 3)
    assert overlap((0, 0, 10, 10), (20, 0, 30, 10)) == 0.0


@pytest.mark.parametrize(
    "kw",
    [
        {"drive_mps": 0.3},
        {"close_box_ratio": 0.0},
        {"arrive_distance_m": 0.3},
        {"arrive_distance_m": 0.8},
        {"aligned_deg": 30.0},
        {"lost_timeout_s": 0.0},
        {"min_person_top_m": -0.1},
        {"max_sidesteps": -1},
    ],
)
def test_bad_settings(kw):
    with pytest.raises(ValueError):
        OwnerApproachConfig(**kw)


def test_finish_status_messages():
    assert finish_status(OwnerApproachState.ARRIVED) == ("arrived", "사용자 앞에 왔어요")
    assert finish_status(OwnerApproachState.BLOCKED)[0] == "stopped"
    assert finish_status(OwnerApproachState.LOST) == ("idle", "주인을 놓쳐 멈췄어요")
    for state in OwnerApproachState:
        assert finish_status(state)[1]


def test_tall_front_is_a_person_whatever_the_point_spread():
    """앞쪽 몰림 비율은 안 본다: 서 있는 사람 0.596, 소파의 사람 0.15~0.78 (2026-12-11 실물)."""
    flow = started()

    flow.update(
        Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.48), 0.1, FrontSolid(40, 200, top_m=0.25)
    )

    assert flow.front_is_person()
    assert flow.state is OwnerApproachState.ARRIVED


def test_one_low_reading_right_after_tall_ones_is_still_a_person():
    """2026-12-14 실물: 주인 앞에서 한 장만 19cm로 재져 비켜 갔다 → 최근 0.5초 최고값을 본다."""
    flow = started()
    tall = FrontSolid(200, 20, top_m=0.22)
    flow.update(Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.9), 0.1, tall)

    flow.update(
        Sighting([CLOSE_OWNER], 0.3), clear(0.3, center=0.48), 0.3, FrontSolid(200, 20, top_m=0.12)
    )

    assert flow.front_is_person()
    assert flow.state is OwnerApproachState.ARRIVED


def test_low_readings_after_the_window_are_not_a_person():
    flow = started()
    flow.update(
        Sighting([CLOSE_OWNER], 0.1), clear(0.1, center=0.9), 0.1, FrontSolid(200, 20, top_m=0.22)
    )

    flow.update(Sighting([CLOSE_OWNER], 0.7), clear(0.7, center=0.9), 0.7, LOW_FRONT)

    assert not flow.front_is_person()


def test_late_depth_keeps_driving_when_last_reading_was_far():
    flow = started()
    flow.update(Sighting([FAR_OWNER], 0.1), clear(0.1, center=1.5), 0.1)

    cmd = flow.update(Sighting([FAR_OWNER], 1.2), clear(0.1, center=1.5), 1.2)

    assert not cmd.is_stop and cmd.reason == "depth_late"
    assert cmd.linear_mps > 0


def test_late_depth_with_nothing_ahead_keeps_driving():
    flow = started()

    cmd = flow.update(Sighting([FAR_OWNER], 1.0), clear(0.1), 1.0)

    assert cmd.reason == "depth_late"


def test_late_depth_stops_when_last_reading_was_near():
    flow = started()

    cmd = flow.update(Sighting([FAR_OWNER], 1.0), clear(0.1, center=0.9), 1.0)

    assert cmd.is_stop and cmd.reason == "no_data"


def test_depth_too_late_stops_even_when_far():
    flow = started()

    cmd = flow.update(Sighting([FAR_OWNER], 2.5), clear(0.1, center=1.9), 2.5)

    assert cmd.is_stop and cmd.reason == "no_data"


def test_late_depth_respects_overhead_obstacle():
    flow = started()
    overhead = OverheadSighting(0.6, 0.1, -0.1, 2.0)

    cmd = flow.update(Sighting([FAR_OWNER], 1.0), clear(0.1, overhead=overhead), 1.0)

    assert cmd.is_stop and cmd.reason == "no_data"
