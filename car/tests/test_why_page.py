from car.why_page import (
    Event,
    FetchRun,
    Step,
    car_events,
    parse_run,
    phone_linked,
    render,
    split_runs,
)

GRAB_FAIL_RUN = [
    "   3.3s === 이리 와 (차 노드): 빛을 찾아 주인 앞으로 ===",
    "  24.0s   차 노드 이리 와 답: {'state': 'arrived', 'msg': '사용자 앞에 왔어요', 'id': 'a'}",
    "  40.0s --- search: 성공 (14초)",
    "  52.0s --- approach_object: 성공 (12초)",
    "  80.0s   재기: {'id': 'b', 'state': 'done', 'result': 'failed', 'reason': 'not_seen'}",
    "  94.0s   답: {'id': 'c', 'state': 'done', 'result': 'failed', 'reason': 'not_seen'}",
    "  94.1s --- grab: 실패 not_seen (42초)",
    "  94.1s 결과: FetchResult(state=<FetchState.FAILED: 'failed'>, reason='grab_failed', "
    "holding=False, msg='리모컨을 못 집었어요')",
    "  94.1s 총 93초",
    "  94.2s 끝",
]


def test_split_runs_on_time_going_back():
    lines = [
        "Traceback (most recent call last):",
        "ImportError: x",
        *GRAB_FAIL_RUN,
        *GRAB_FAIL_RUN[:3],
    ]

    runs = split_runs(lines)

    assert len(runs) == 3
    assert runs[0][0].startswith("Traceback")
    assert runs[1] == GRAB_FAIL_RUN
    assert len(runs[2]) == 3


def test_grab_failure_reason_in_easy_words():
    run = parse_run(GRAB_FAIL_RUN)

    assert run.finished and not run.ok
    assert [s.name for s in run.steps] == [
        "이리 와 (빛 찾아 주인 앞)",
        "인형 찾기",
        "인형 앞까지 가기",
        "잡기",
    ]
    assert run.steps[-1] == Step("잡기", False, 42, run.steps[-1].why)
    assert "손목 카메라로 물건을 못 봤어요" in run.why
    assert run.total_s == 93
    assert run.result_msg == "물건을 못 집었어요"  # 인형인데 기록에 '리모컨'이라 나오는 것을 감춤


def test_obstacle_stop_and_release_without_reply():
    obstacle = parse_run(
        [
            "  72.8s === 리모컨에 다가가는 중 ===",
            "  75.8s   차 노드 물건 앞에 가기 → {'state': 'stopped', "
            "'msg': '물건 앞에 다른 장애물이 있어 멈췄어요', 'id': 'x'}",
            "  76.3s --- approach_object: 실패 approach_failed (4초)",
            "  77.1s 끝",
        ]
    )
    release = parse_run(
        [
            " 267.0s 5단계 건네기: release (물건을 당기면 놓는다)",
            " 297.0s   답: None",
            " 297.0s --- release: 실패 holding (30초)",
            " 297.2s 끝",
        ]
    )

    assert "40cm" in obstacle.why
    assert "답하지 않았어요" in release.why


def test_unfinished_and_crashed_runs():
    assert not parse_run(GRAB_FAIL_RUN[:3]).finished
    crashed = parse_run(["Traceback (most recent call last):", "ImportError: cannot import"])
    assert "오류" in crashed.why


def test_owner_call_failure_in_steps():
    run = parse_run(
        ["  50.0s   차 노드 이리 와 답: {'state': 'idle', 'msg': '빛을 못 찾았어요'}", "  50.1s 끝"]
    )

    assert not run.steps[0].ok
    assert run.why == "주인 앞에 못 갔어요"


CAR_LOG = [
    "\x1b[0m[INFO] [1797399198.72] [watchout_car]: grab (button) → fetch teddy started\x1b[0m",
    "\x1b[0m[INFO] [1797399248.42] [watchout_car]: owner call finished (round 1): "
    "OwnerFindResult(found=True, reason='beacon', by_beacon=True, bearing_deg=59.0)\x1b[0m",
    "\x1b[0m[INFO] [1797399275.76] [watchout_car]: approach object finished: obstacle, "
    "object now front 0.81 m left -0.11 m\x1b[0m",
    "\x1b[0m[INFO] [1797399277.34] [watchout_car]: fetch teddy finished: exit 2\x1b[0m",
    "\x1b[0m[INFO] [1797399300.00] [watchout_car]: fetch cancelled by stop (button)\x1b[0m",
    "\x1b[0m[INFO] [1797399301.00] [watchout_car]: owner call finished (round 2): "
    "OwnerFindResult(found=False, reason='not_found', by_beacon=False, bearing_deg=None)\x1b[0m",
    "\x1b[0m[INFO] [1797399869.96] [watchout_car]: link lost (phone)\x1b[0m",
    "\x1b[0m[INFO] [1797399870.00] [watchout_car]: approach user (fetch) → x\x1b[0m",  # 안 보임
    "아무 줄",
]


def test_car_events_in_easy_words():
    events = car_events(CAR_LOG)

    texts = [e.text for e in events]
    assert texts[0] == "🐶 물어와 시작"
    assert texts[1] == "💡 워치 빛을 찾아 주인 앞에 왔어요"
    assert texts[2] == "📦 물건 앞에 못 감 (obstacle)"
    assert texts[3].startswith("🐶 물어와 끝")
    assert texts[4] == "⛔ 물어와가 취소됐어요: 폰 버튼"
    assert "물건(인형)을 못 찾았어요" in texts[5]
    assert texts[6].startswith("📵")
    assert len(events) == 7
    assert events[2].bad and not events[1].bad


def test_phone_linked_from_last_link_event():
    assert phone_linked([]) is None
    assert phone_linked([Event(1, "📶 폰이 다시 연결됐어요"), Event(2, "📵 끊김", True)]) is False
    assert phone_linked([Event(1, "📵 끊김", True), Event(2, "📶 다시")]) is True


def test_render_escapes_log_text_and_shows_reason():
    run = FetchRun(
        steps=[Step("잡기", False, 42, "<b>나쁜</b> 이유")], finished=True, why="<script>"
    )
    page = render(
        run, 1797399277.0, [Event(1797399277.0, "<i>x</i>")], {"차 프로그램": True}, 1797399300.0
    )

    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    assert "&lt;b&gt;나쁜&lt;/b&gt;" in page
    assert "❌ 물어와 실패" in page
    assert "http-equiv='refresh'" in page
    assert "차 프로그램: <span class='ok'>켜짐</span>" in page


def test_render_without_records():
    page = render(None, None, [], {}, 0.0)

    assert "아직 물어와 기록이 없어요" in page
    assert "기록 없음" in page
