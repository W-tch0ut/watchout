"""fetch_flow 테스트: 가져오기 단계 잇기와 실패 처리 (가짜 단계 결과)."""

import pytest

from car.fetch_flow import FetchFlow, FetchState, Step, StepKind, StepResult

OK = StepResult(True)
XY = (0.9, 0.1)


def found(xy=XY):
    return StepResult(True, object_xy_m=xy)


def kinds(flow, results):
    """결과를 차례로 넣고, 지나간 단계 이름을 돌려준다."""
    seen = [flow.step.kind]
    for r in results:
        nxt = flow.step_done(r)
        if nxt is None:
            break
        seen.append(nxt.kind)
    return seen


def test_happy_path_goes_through_all_steps():
    flow = FetchFlow()
    flow.start("remote")

    seen = kinds(flow, [found(), OK, OK, OK, OK])

    assert seen == [
        StepKind.SEARCH,
        StepKind.APPROACH_OBJECT,
        StepKind.GRAB,
        StepKind.GO_TO_OWNER,
        StepKind.RELEASE,
    ]
    assert flow.state is FetchState.DONE
    assert flow.result.msg == "리모컨 가져왔어요"
    assert not flow.result.holding
    assert flow.step is None


def test_search_position_is_passed_to_approach():
    flow = FetchFlow()
    flow.start("cup")

    step = flow.step_done(found((1.2, -0.3)))

    assert step == Step(StepKind.APPROACH_OBJECT, "cup", (1.2, -0.3))


def test_not_found_ends_with_message():
    flow = FetchFlow()
    flow.start("remote")

    assert flow.step_done(StepResult(False, "not_found")) is None
    assert flow.state is FetchState.FAILED
    assert flow.result.reason == "not_found"
    assert flow.result.msg == "리모컨을 못 찾았어요"
    assert not flow.result.holding


def test_found_but_cannot_locate():
    flow = FetchFlow()
    flow.start("remote")

    flow.step_done(StepResult(True))

    assert flow.result.reason == "cannot_locate"


def test_cannot_reach_object():
    flow = FetchFlow()
    flow.start("remote")
    flow.step_done(found())

    flow.step_done(StepResult(False, "blocked"))

    assert flow.result.reason == "cannot_reach"


def test_grab_retry_starts_over_once_then_gives_up():
    flow = FetchFlow()
    flow.start("remote")
    flow.step_done(found())
    flow.step_done(OK)

    again = flow.step_done(StepResult(False, "empty", retry=True))
    assert again.kind is StepKind.SEARCH  # 처음부터 한 번 더
    flow.step_done(found())
    flow.step_done(OK)
    flow.step_done(StepResult(False, "empty", retry=True))

    assert flow.state is FetchState.FAILED
    assert flow.result.reason == "grab_failed"
    assert flow.result.msg == "리모컨을 못 집었어요"


def test_grab_failure_without_retry_gives_up_at_once():
    flow = FetchFlow()
    flow.start("glasses")
    flow.step_done(found())
    flow.step_done(OK)

    flow.step_done(StepResult(False, "not_trained", retry=False))

    assert flow.result.reason == "grab_failed"
    assert flow.result.msg == "안경을 못 집었어요"


def test_owner_not_found_keeps_holding():
    flow = FetchFlow()
    flow.start("phone")
    kinds(flow, [found(), OK, OK])

    flow.step_done(StepResult(False, "lost"))

    assert flow.result.reason == "owner_not_found"
    assert flow.result.holding
    assert flow.holding


def test_release_waits_once_more_then_keeps_holding():
    flow = FetchFlow()
    flow.start("remote")
    kinds(flow, [found(), OK, OK, OK])

    again = flow.step_done(StepResult(False, "holding"))
    assert again.kind is StepKind.RELEASE
    flow.step_done(StepResult(False, "holding"))

    assert flow.result.reason == "not_taken"
    assert flow.result.holding


def test_release_second_try_ok():
    flow = FetchFlow()
    flow.start("remote")
    kinds(flow, [found(), OK, OK, OK, StepResult(False, "holding")])

    flow.step_done(OK)

    assert flow.state is FetchState.DONE


def test_stop_anytime():
    flow = FetchFlow()
    flow.start("remote")
    flow.step_done(found())

    flow.stop()

    assert flow.state is FetchState.STOPPED
    assert flow.step is None
    assert flow.step_done(OK) is None
    assert flow.result.msg == "멈췄어요"


def test_status_messages_follow_steps():
    flow = FetchFlow()
    flow.start("medicine")
    msgs = [flow.status_msg()]
    for r in [found(), OK, OK, OK]:
        flow.step_done(r)
        msgs.append(flow.status_msg())

    assert msgs == [
        "약 찾는 중",
        "약에 다가가는 중",
        "약 집는 중",
        "약 가져가는 중",
        "약 건네는 중",
    ]


def test_unknown_target_and_bad_settings():
    with pytest.raises(ValueError):
        FetchFlow().start("banana")
    with pytest.raises(ValueError):
        FetchFlow(max_attempts=0)
