"""object_search 테스트 (#136). 진짜 팔·카메라 대신 가짜 인식 결과를 쓴다."""

import pytest

from car.object_search import (
    FETCH_SEARCH,
    Action,
    ActionKind,
    Detection,
    ObjectSearch,
    SearchConfig,
    SearchState,
    View,
)

REMOTE = frozenset({"remote"})
# 둘러보기·후보 확인 동작은 받침 세 곳으로 본다 (기본 다섯 곳 순서는 아래 따로 확인)
THREE_PANS = (0.0, 60.0, -60.0)
THREE = SearchConfig(pans_deg=THREE_PANS)


def remote(score=0.6, x=300.0, y=250.0):
    return Detection("remote", score, (x - 60, y - 20, x + 60, y + 20))


def run_actions(search, now):
    """next_action을 다 해 준다 (실행하는 쪽 흉내). 한 일을 돌려준다."""
    done = []
    while (action := search.next_action()) is not None:
        done.append(action)
        search.action_done(now)
    return done


def look(search, detections, start, seconds, step=0.1):
    """settle 뒤 seconds 동안(끝 시각 한 장 더) 사진을 넣고, 마지막 시각을 돌려준다."""
    count = round(seconds / step) + 1
    t = start
    for k in range(count + 1):
        t = start + k * step  # 더하기를 되풀이하면 생기는 오차를 피한다
        search.update(detections, t)
    return t


def test_views_cover_three_headings_near_then_far():
    # 받침 0 → +30 → +60 → -30 → -60° (60°만 보면 30° 언저리가 사각지대, 2026-12-14 실물)
    views = SearchConfig().views()
    assert views[:2] == [View(0, 0, -30), View(0, 0, -15)]
    assert [v.pan_deg for v in views[:10]] == [0, 0, 30, 30, 60, 60, -30, -30, -60, -60]
    assert [v.car_heading_deg for v in views[::10]] == [0, 120, 240]
    assert len(views) == 30


def test_fetch_search_looks_only_in_front():
    # 물어와: 차가 주인을 등지고 서니 뒤쪽은 안 보고 차도 돌지 않는다
    views = FETCH_SEARCH.views()
    assert len(views) == 10
    assert {v.car_heading_deg for v in views} == {0}
    assert FETCH_SEARCH.collect_all


def test_start_sets_search_pose_and_near_tilt():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)

    done = run_actions(search, 0.0)

    assert done == [Action(ActionKind.ARM_POSE, "high_wide"), Action(ActionKind.ARM_TILT, -30.0)]
    assert search.state is SearchState.SETTLING


def test_no_counting_while_moving_or_settling():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    search.update([remote()] * 1, 0.0)  # 아직 움직이는 중
    run_actions(search, 1.0)
    search.update([remote()], 1.2)  # settle 0.5초 안
    search.update([remote()], 1.3)

    assert search.state is SearchState.SETTLING


def test_found_after_three_frames_in_first_view():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    run_actions(search, 0.0)

    for t in (0.5, 0.6, 0.7):
        search.update([remote(score=0.5 + t / 10)], t)

    assert search.state is SearchState.FOUND
    found = search.found
    assert found.name == "remote"
    assert found.hits == 3
    assert found.view == View(0, 0, -30)
    assert found.center == pytest.approx((300, 250))
    assert search.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_low_score_and_other_objects_do_not_count():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    run_actions(search, 0.0)

    look(search, [remote(score=0.3), Detection("cup", 0.9, (0, 0, 10, 10))], 0.5, 1.4)

    assert search.found is None


def test_misses_between_hits_are_ok():
    # 실물 2m: 14장 중 11장만 잡혔다
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    run_actions(search, 0.0)

    for t, frame in [(0.5, [remote()]), (0.6, []), (0.7, [remote()]), (0.8, []), (0.9, [remote()])]:
        search.update(frame, t)

    assert search.state is SearchState.FOUND


def test_moves_to_far_view_then_next_pan():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    run_actions(search, 0.0)

    t = look(search, [], 0.5, 1.5)
    assert search.state is SearchState.MOVING
    assert run_actions(search, t) == [Action(ActionKind.ARM_TILT, 15.0)]  # -30 → -15
    assert search.view == View(0, 0, -15)

    t = look(search, [], t + 0.5, 1.5)
    assert run_actions(search, t) == [
        Action(ActionKind.ARM_PAN, 60.0),
        Action(ActionKind.ARM_TILT, -15.0),  # -15 → -30
    ]


def test_car_turn_centers_pan_first():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    t = 0.0
    seen = []
    for _ in range(6):
        seen += run_actions(search, t)
        t = look(search, [], t + 0.5, 1.5)
    turn_moves = run_actions(search, t)

    assert turn_moves == [
        Action(ActionKind.ARM_PAN, 0.0),
        Action(ActionKind.CAR_TURN, 120.0),
        Action(ActionKind.ARM_TILT, -15.0),
    ]
    assert search.view == View(120, 0, -30)


def test_not_found_after_all_views():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    t = 0.0
    while search.state not in (SearchState.NOT_FOUND, SearchState.TIME_LIMIT):
        run_actions(search, t)
        t = look(search, [], t + 0.5, 1.5)

    assert search.state is SearchState.NOT_FOUND
    assert search.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_found_after_car_turn_reports_heading():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)
    t = 0.0
    while search.view is None or search.view.car_heading_deg == 0:
        run_actions(search, t)
        t = look(search, [], t + 0.5, 1.5)
    run_actions(search, t)
    look(search, [remote()], t + 0.5, 0.5)

    assert search.state is SearchState.FOUND
    assert search.found.view.car_heading_deg == 120


def test_time_limit():
    search = ObjectSearch(REMOTE, SearchConfig(max_run_s=5.0))
    search.start(0.0)
    run_actions(search, 0.0)

    assert search.update([], 5.0) is SearchState.TIME_LIMIT
    assert search.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_stop_drops_everything():
    search = ObjectSearch(REMOTE, THREE)
    search.start(0.0)

    search.stop()

    assert search.next_action() is None
    assert search.state is SearchState.STOPPED
    assert search.update([remote()], 1.0) is SearchState.STOPPED
    assert search.finish_actions() == []


def test_needs_targets():
    with pytest.raises(ValueError):
        ObjectSearch(frozenset())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_score": 1.5},
        {"confirm_frames": 0},
        {"observe_s": 0},
        {"pans_deg": ()},
        {"near_tilt_deg": -10, "far_tilt_deg": -15},  # 가까운 곳이 더 숙여야 함
        {"far_tilt_deg": 5},
        {"sure_min_score": 1.5},
        {"sure_frames": -1},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        SearchConfig(**kwargs)


# ---------- 도는 동안 보고, 후보는 멈춰서 확인 (2026-12-04) ----------


def to_first_pan(search, now=0.0):
    """처음 두 곳(받침 0°, 가까운·먼 곳)을 아무것도 없이 보고, 받침을 +60°로 돌리기 직전까지."""
    search.start(now)
    run_actions(search, now)
    t = look(search, [], now, 2.0)
    while search.next_action() is not None and search.next_action().kind is not ActionKind.ARM_PAN:
        search.action_done(t)
    t = look(search, [], t, 2.0)
    assert search.next_action() == Action(ActionKind.ARM_PAN, 60.0)
    return t


def test_candidate_seen_while_panning_is_checked_standing_still():
    search = ObjectSearch(REMOTE, THREE)
    t = to_first_pan(search)

    search.action_started(t)
    search.update_moving([remote(score=0.35)], t + 1.0)  # 1초에 약 34° 돈 곳, 화면 가운데 근처
    search.action_done(t + 2.0)

    assert search.confirming
    assert search.view == View(0.0, pytest.approx(36.1, abs=0.5), -15.0)
    assert search.next_action() == Action(ActionKind.ARM_PAN, search.view.pan_deg)
    run_actions(search, t + 3.0)
    look(search, [remote(score=0.6)], t + 3.0, 2.0)
    assert search.state is SearchState.FOUND
    assert search.found.view == search.view


def test_rejected_candidate_goes_back_to_the_planned_view():
    search = ObjectSearch(REMOTE, THREE)
    t = to_first_pan(search)
    search.action_started(t)
    search.update_moving([remote(score=0.35)], t + 1.0)
    search.action_done(t + 2.0)
    run_actions(search, t + 3.0)

    t = look(search, [], t + 3.0, 2.0)  # 멈춰서 보니 없다

    assert not search.confirming
    assert search.view == View(0.0, 60.0, -30.0)
    assert run_actions(search, t) == [
        Action(ActionKind.ARM_PAN, 60.0),
        Action(ActionKind.ARM_TILT, -15.0),
    ]


def test_low_score_or_tilting_is_not_a_candidate():
    search = ObjectSearch(REMOTE, THREE)
    t = to_first_pan(search)
    search.action_started(t)
    search.update_moving([remote(score=0.2)], t + 1.0)
    search.action_done(t + 2.0)
    assert not search.confirming

    search.action_started(t + 2.0)  # 다음 일은 손목 숙이기
    assert search.next_action().kind is ActionKind.ARM_TILT
    search.update_moving([remote(score=0.9)], t + 2.5)
    search.action_done(t + 3.0)
    assert not search.confirming


def test_candidate_at_screen_edge_turns_the_base_further():
    search = ObjectSearch(REMOTE, THREE)
    t = to_first_pan(search)
    search.action_started(t)

    # 받침은 아직 0°쯤, 물건은 화면 왼쪽 끝 → 약 33° 왼쪽
    search.update_moving([remote(score=0.35, x=0.0)], t)
    search.action_done(t + 2.0)

    assert search.view.pan_deg == pytest.approx(33.0)


def test_candidate_behind_the_base_range_turns_the_car():
    search = ObjectSearch(REMOTE, SearchConfig(car_turns=1, pans_deg=THREE_PANS))
    search.start(0.0)
    t = 0.0
    while True:
        action = search.next_action()
        if action is None:
            t = look(search, [], t, 2.0)
        elif action.kind is ActionKind.CAR_TURN:
            break
        else:
            search.action_done(t)
        assert search.state is not SearchState.NOT_FOUND
    search.action_started(t)
    search.update_moving([remote(score=0.35, x=640.0)], t + 1.0)  # 차가 50° 돈 곳, 화면 오른쪽 끝
    search.action_done(t + 3.0)

    # 방향 50 - 33 = 17°, 차는 120°에 있으니 받침 -103° → 받침으로 안 닿아 차를 돌린다
    assert search.view == View(pytest.approx(17.0), 0.0, -15.0)
    assert search.next_action() == Action(ActionKind.CAR_TURN, pytest.approx(-103.0))


def test_same_direction_is_not_confirmed_twice_and_confirms_are_limited():
    search = ObjectSearch(REMOTE, SearchConfig(max_confirms=1, pans_deg=THREE_PANS))
    t = to_first_pan(search)
    search.action_started(t)
    search.update_moving([remote(score=0.35)], t + 1.0)
    search.action_done(t + 2.0)
    run_actions(search, t + 3.0)
    t = look(search, [], t + 3.0, 2.0)  # 아니었다

    search.action_started(t)
    search.update_moving([remote(score=0.9, x=100.0)], t + 1.0)  # 다른 방향이지만 확인 횟수 끝
    search.action_done(t + 2.0)

    assert not search.confirming


# ---------- 다 둘러보며 후보 모으기 (collect_all) ----------

COLLECT = SearchConfig(collect_all=True, car_turns=0, pans_deg=THREE_PANS)


def look_everywhere(search, frames_by_view, t=0.0):
    """모든 곳을 차례로 본다. frames_by_view[k]는 k번째로 보는 곳에서 넣을 인식 결과."""
    k = 0
    while search.state not in (SearchState.FOUND, SearchState.NOT_FOUND):
        if search.next_action() is not None:
            run_actions(search, t)
            continue
        t = look(search, frames_by_view.get(k, []), t, 2.0)
        k += 1
    return t


def test_collect_all_keeps_looking_after_a_good_view_and_picks_the_best():
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)

    look_everywhere(search, {0: [remote(score=0.45)], 3: [remote(score=0.7, x=100.0)]})

    assert search.state is SearchState.FOUND
    assert [round(c.score, 2) for c in search.candidates] == [0.45, 0.7]
    assert search.found.score == pytest.approx(0.7)
    assert search.found.view == View(0.0, 60.0, -15.0)


def test_collect_all_counts_weak_views_with_one_good_frame_as_candidates():
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)
    search_weak = ObjectSearch(REMOTE, COLLECT)
    search_weak.start(0.0)

    look_everywhere(search, {1: [remote(score=0.28)]})  # 0.3을 한 번도 못 넘음
    look_everywhere(search_weak, {1: [remote(score=0.41)]})

    assert search.state is SearchState.NOT_FOUND
    assert search_weak.state is SearchState.FOUND


def test_collect_all_time_limit_still_returns_candidates():
    search = ObjectSearch(REMOTE, SearchConfig(collect_all=True, max_run_s=5.0))
    search.start(0.0)
    run_actions(search, 0.0)
    t = look(search, [remote(score=0.6)], 0.0, 2.0)
    run_actions(search, t)

    search.update([], 6.0)

    assert search.state is SearchState.FOUND
    assert search.found.score == pytest.approx(0.6)
    assert search.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_collect_all_stops_early_when_one_view_is_sure():
    # 목도리 한 인형 1.1m: 1.5초에 0.5 이상이 5장 넘게 → 다 둘러보지 않고 바로 끝 (2026-12-07)
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)

    look_everywhere(search, {1: [remote(score=0.55)]})

    assert search.state is SearchState.FOUND
    assert search.sure
    assert search.found.view == View(0.0, 0.0, -15.0)
    assert len(search.candidates) == 1
    assert search.finish_actions() == [Action(ActionKind.ARM_FOLD)]


def test_collect_all_a_few_good_frames_are_not_sure():
    # 재킷 착각: 0.54 한두 장 → 바로 끝내지 않고 후보로만 모은다
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)
    run_actions(search, 0.0)

    for t, score in [(0.5, 0.54), (0.6, 0.35), (0.7, 0.52), (0.8, 0.35)]:
        search.update([remote(score=score)], t)

    assert search.state is SearchState.OBSERVING
    assert not search.sure


def test_collect_all_without_sure_looks_everywhere():
    search = ObjectSearch(REMOTE, SearchConfig(collect_all=True, car_turns=0, sure_frames=0))
    search.start(0.0)

    look_everywhere(search, {0: [remote(score=0.9)]})

    assert search.state is SearchState.FOUND
    assert not search.sure
    assert len(search.candidates) == 1


def test_collect_all_many_weak_frames_are_a_candidate():
    # 2026-12-14 실물: 옆으로 누운 인형 1.1m가 0.25~0.39로만 여러 장 → 가까이 가서 다시 본다
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)

    look_everywhere(search, {1: [remote(score=0.32)]})

    assert search.state is SearchState.FOUND
    assert [round(c.score, 2) for c in search.candidates] == [0.32]


def test_collect_all_one_strong_frame_is_a_candidate():
    # 2026-12-11 실물: 곳마다 한 장씩(0.51)만 잡혀 후보가 없었다
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)
    run_actions(search, 0.0)
    t = look(search, [], 0.0, 1.0)  # 0.5초 서서 기다린 뒤 보기 시작
    search.update([remote(score=0.55)], t + 0.05)
    t = look(search, [], t + 0.1, 1.5)

    look_everywhere(search, {}, t)

    assert search.state is SearchState.FOUND
    assert search.found.hits == 1
    assert search.found.score == pytest.approx(0.55)


def test_one_weak_frame_is_not_a_candidate():
    search = ObjectSearch(REMOTE, COLLECT)
    search.start(0.0)
    run_actions(search, 0.0)
    t = look(search, [], 0.0, 1.0)
    search.update([remote(score=0.45)], t + 0.05)
    t = look(search, [], t + 0.1, 1.5)

    look_everywhere(search, {}, t)

    assert search.state is SearchState.NOT_FOUND
