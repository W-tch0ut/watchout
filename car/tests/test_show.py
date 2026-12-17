"""재롱잔치 순서표·진행 테스트 (#252). 모터·팔 없이 시간만 흘려 본다."""

import math

import pytest

from car import show
from car.show import (
    ARM_ID_PREFIX,
    ARM_WAIT_S,
    MAX_SHOW_S,
    MAX_SHOW_STRAFE_MPS,
    MAX_SHOW_TURN_RAD_S,
    SHOWS,
    ShowRunner,
    wheel_plan,
)

DT = 0.1


# 진행 시험에만 쓰는 짧은 순서표 (진짜 재롱은 dance · dance2). 팔 칸만 / 바퀴 칸만
TEST_WAVE = (
    show._arm("팔 번쩍", show.ARM_RAISE),
    show._arm_dance("팔 인사", ("hello", "wave"), cue=True),
    show._arm("팔 접기", show.ARM_FOLD),
)
TEST_SPIN = (show._spin("빙글빙글 한 바퀴"),)


@pytest.fixture(autouse=True)
def short_shows(monkeypatch):
    monkeypatch.setitem(show.SHOWS, "wave", ("팔 인사 시험", TEST_WAVE))
    monkeypatch.setitem(show.SHOWS, "spin", ("빙글 시험", TEST_SPIN))


def run(
    runner: ShowRunner,
    until: float,
    start: float = 0.0,
    arm_answer_s: float | None = 1.0,
    pan_answer_s: float | None = None,
):
    """runner를 DT마다 돌린다. 팔 명령은 arm_answer_s초 뒤 done으로 답한다 (None이면 답 안 함).

    pan_answer_s를 주면 받침 돌리기(pan)만 그 시간 뒤에 답한다 (이미 정면이면 팔이 바로 답함).

    (끝난 시각, 바퀴 기록 [(t, out)], 팔 명령들, 소리 신호들, arm_lost 시각들)을 돌려준다.
    """
    t = start
    outs, arms, cues, lost = [], [], [], []
    waiting: list[tuple[float, str]] = []
    while t <= start + until:
        for due, cmd_id in list(waiting):
            if t >= due:
                runner.on_arm_done(cmd_id)
                waiting.remove((due, cmd_id))
        tick = runner.update(t)
        outs.append((t, tick.out))
        if tick.arm_cmd is not None:
            arms.append(tick.arm_cmd)
            answer_s = arm_answer_s
            if pan_answer_s is not None and tick.arm_cmd.get("cmd") == "pan":
                answer_s = pan_answer_s
            if answer_s is not None:
                waiting.append((t + answer_s, tick.arm_cmd["id"]))
        if tick.cue:
            cues.append(tick.cue)
        if tick.arm_lost:
            lost.append(t)
        if tick.finished:
            return t, outs, arms, cues, lost
        t = round(t + DT, 6)
    return None, outs, arms, cues, lost


def integrate(outs: list[tuple[float, tuple[float, float, float]]]) -> tuple[float, float, float]:
    """보낸 속도를 DT마다 더해 (앞, 옆, 각도)를 구한다 (차가 실제로 간 양의 어림)."""
    x = y = a = 0.0
    for _, (vx, vy, wz) in outs:
        x += vx * DT
        y += vy * DT
        a += wz * DT
    return x, y, a


# ── 순서표 안전 규칙 ──────────────────────────────────


@pytest.mark.parametrize("name", list(SHOWS))
def test_every_show_only_turns_or_strafes_slowly(name):
    for step in SHOWS[name][1]:
        assert abs(step.wz) <= MAX_SHOW_TURN_RAD_S
        assert abs(step.vy) <= MAX_SHOW_STRAFE_MPS
        assert step.duration_s >= 0


@pytest.mark.parametrize("name", list(SHOWS))
def test_every_show_comes_back_to_the_same_spot(name):
    total, side, turn = wheel_plan(SHOWS[name][1])
    assert total <= MAX_SHOW_S
    assert side == pytest.approx(0.0)  # 옆으로 밀려나지 않는다
    # 돌기는 한 바퀴 단위라 처음 보던 쪽을 다시 본다
    assert (turn / (2 * math.pi)) == pytest.approx(round(turn / (2 * math.pi)))


@pytest.mark.parametrize("name", list(SHOWS))
def test_every_wiggle_step_is_whole_round_trips(name):
    for step in SHOWS[name][1]:
        if step.half_s > 0 and step.arm is None:
            trips = step.duration_s / step.period_s
            assert trips == pytest.approx(round(trips))


@pytest.mark.parametrize("name", list(SHOWS))
def test_wheels_stay_still_while_arm_is_tall(name):
    # 팔 서비스 규칙: high(35cm 넘음)는 차가 서 있을 때만. high부터 접기가 끝날 때까지 바퀴 0
    tall = False
    for step in SHOWS[name][1]:
        if step.arm is not None and step.arm.get("name") in show.TALL_POSES:
            tall = True
        if tall:
            assert step.wz == 0.0 and step.vy == 0.0, step.label
        if step.arm == show.ARM_FOLD:
            tall = False
    assert not tall  # 끝에는 접혀 있다


def test_shows_with_arm_end_by_folding():
    for _, steps in SHOWS.values():
        arm_steps = [s for s in steps if s.arm is not None]
        if arm_steps:
            assert arm_steps[-1].arm == show.ARM_FOLD


def test_first_step_has_no_cue_because_start_status_is_the_first_sound():
    for _, steps in SHOWS.values():
        assert not steps[0].cue


# ── 고르기 ────────────────────────────────────────────


def test_start_returns_label_or_none():
    runner = ShowRunner()
    assert runner.start("moonwalk", arm_ready=True) is None
    assert not runner.active
    assert runner.start("dance", arm_ready=True) == "재롱 1"
    assert runner.active and runner.name == "dance"
    assert runner.start("dance2", arm_ready=True) == "재롱 2"
    assert runner.name == "dance2"


def test_only_two_fixed_dances_no_random_pick():
    # 2026-12-15 사용자 결정: 무작위 묘기 대신 정해진 재롱 1·2 (테스트용 짧은 순서표는 빼고 셈)
    real = {n for n in SHOWS if n not in ("wave", "spin")}
    assert real == {"dance", "dance2"}
    # 옛 이름(trick)은 protocol.show_name이 dance2로 바꿔 준다. 순서표에는 없다
    assert ShowRunner().start("trick", arm_ready=True) is None


# ── 진행 ──────────────────────────────────────────────


def test_dance_with_arm_runs_all_steps_and_returns_to_spot():
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    end, outs, arms, cues, lost = run(runner, 60)
    assert end is not None and not runner.active
    cmds = [a["cmd"] for a in arms]
    # 들기 → 받침 가운데(#333) → 팔 춤 한 번에(멈추지 않고 흐름) → 접기
    assert cmds == ["pose", "pan", "dance", "pose"]
    assert arms[0]["name"] == "high" and arms[-1]["name"] == "fold"
    assert arms[1]["pan_deg"] == 0
    assert arms[2]["moves"] == ["wave", "groove", "hello"]  # 꾸벅 인사(정면)는 마지막
    assert arms[2]["bpm"] == show.SHOW_BPM  # 음악과 같은 박자
    assert all(a["id"].startswith(ARM_ID_PREFIX) and a["source"] == "car" for a in arms)
    assert len({a["id"] for a in arms}) == len(arms)  # id가 겹치지 않는다
    assert cues == ["휙 돌아보기", "도리도리", "팔 번쩍", "팔 춤"]
    assert lost == []
    x, y, a = integrate(outs)
    assert x == 0.0  # 앞뒤로 가지 않는다
    assert y == pytest.approx(0.0, abs=0.01)
    assert a == pytest.approx(0.0, abs=0.15)  # 실룩만 해서 처음 보던 쪽 그대로 (0.1초 칸 오차)


def test_dance_without_arm_skips_arm_steps():
    runner = ShowRunner()
    runner.start("dance", arm_ready=False)
    end, outs, arms, _, _ = run(runner, 30)
    assert arms == []
    total, _, _ = wheel_plan(show.DANCE)
    assert end == pytest.approx(total, abs=0.3)


def test_waits_for_arm_done_before_next_step():
    runner = ShowRunner()
    runner.start("wave", arm_ready=True)
    first = runner.update(0.0)
    assert first.arm_cmd["name"] == "high"
    for i in range(1, 30):  # 3초 동안 답이 없으면 다음 칸으로 가지 않는다
        assert runner.update(i * DT).arm_cmd is None
    runner.on_arm_done("show-999")  # 다른 id는 무시
    assert runner.update(3.0).arm_cmd is None
    runner.on_arm_done(first.arm_cmd["id"])
    nxt = runner.update(3.1)
    assert nxt.arm_cmd["cmd"] == "dance"
    assert nxt.cue == "팔 인사"


def test_wheels_do_not_move_while_waiting_for_the_arm():
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    t = 0.0
    while runner.active:
        tick = runner.update(t)
        if tick.arm_cmd and tick.arm_cmd["name"] == "high":
            break
        t += DT
    for _ in range(30):  # 팔이 3초 동안 답하지 않아도 바퀴는 서 있다
        t += DT
        assert runner.update(t).out == (0.0, 0.0, 0.0)


def test_silent_arm_after_raise_ends_the_show_without_more_wheels():
    # 팔이 높이 들린 채일 수 있으니 남은 실룩을 하지 않고 그 자리에서 끝낸다
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    end, outs, arms, _, lost = run(runner, 60, arm_answer_s=None)
    assert end is not None and not runner.active
    assert len(arms) == 1  # 팔 번쩍 하나만 보냄
    assert len(lost) == 1
    # 실룩 + 휙 돌아보기 + 도리도리 + 실룩 뒤
    raised_at = 2 * show.BEAT_S + 2 * show.LOOK_BACK_S + 4 * show.BEAT_S + 2 * show.BEAT_S
    assert end == pytest.approx(raised_at + ARM_WAIT_S, abs=0.3)
    assert all(out == (0.0, 0.0, 0.0) for t, out in outs if t > raised_at + 0.05)


def test_stop_ends_now_and_says_whether_arm_was_up():
    runner = ShowRunner()
    runner.start("spin", arm_ready=True)
    runner.update(0.0)
    assert runner.stop() is False  # 팔을 안 썼다
    assert not runner.active
    assert runner.update(0.1) == show.STILL

    runner.start("wave", arm_ready=True)
    runner.update(0.0)  # 팔 번쩍 보냄
    assert runner.stop() is True  # 팔이 움직이는 중 → 팔에도 stop


def test_stop_after_fold_finished_does_not_need_arm_stop():
    runner = ShowRunner()
    runner.start("wave", arm_ready=True)
    t, sent = 0.0, []
    while runner.active:
        tick = runner.update(t)
        if tick.arm_cmd:
            sent.append(tick.arm_cmd)
            runner.on_arm_done(tick.arm_cmd["id"])
        t += DT
    assert sent[-1]["name"] == "fold"
    assert runner.stop() is False  # 이미 끝남


def test_restart_starts_from_first_step():
    runner = ShowRunner()
    runner.start("dance", arm_ready=False)
    run(runner, 3)  # 실룩·도리도리 중간쯤
    runner.start("spin", arm_ready=False)
    tick = runner.update(10.0)
    assert tick.out == (0.0, 0.0, show.SPIN_WZ)


def test_arm_ids_keep_counting_across_shows():
    runner = ShowRunner()
    runner.start("wave", arm_ready=True)
    a = runner.update(0.0).arm_cmd["id"]
    runner.stop()
    runner.start("wave", arm_ready=True)
    b = runner.update(1.0).arm_cmd["id"]
    assert a != b  # 늦게 온 옛 답이 새 재롱을 넘기지 않게
    runner.on_arm_done(a)
    assert runner.update(1.1).arm_cmd is None  # 옛 id 답으로는 다음 칸에 안 간다


def test_wiggle_changes_direction_every_half():
    step = show.DANCE[0]
    assert ShowRunner._speed(step, 0.1)[2] == step.wz
    assert ShowRunner._speed(step, step.half_s + 0.05)[2] == -step.wz
    assert ShowRunner._speed(step, 2 * step.half_s + 0.05)[2] == step.wz


def test_dance_is_about_twenty_five_seconds_with_a_real_arm():
    # 팔: high 약 3.7초, 접기 약 3.4초라 3.6초로 본다. 팔 춤 칸은 춤 길이(9.6초)만큼 간다
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    end, _, arms, _, _ = run(runner, 60, arm_answer_s=3.6, pan_answer_s=0.2)
    assert [a["cmd"] for a in arms] == ["pose", "pan", "dance", "pose"]
    assert end == pytest.approx(show.DANCE_TARGET_S, abs=1.5)


def test_dori_swings_both_sides_of_the_start_and_comes_back():
    # 2026-12-11 사용자 결정: 옆으로 총총 대신 제자리 도리도리 (가운데를 두고 좌우로)
    step = next(st for st in show.DANCE if st.centered)
    assert step.vy == 0.0
    angle, lo, hi = 0.0, 0.0, 0.0
    t = 0.0
    while t < step.duration_s - 1e-9:
        angle += ShowRunner._speed(step, t)[2] * 0.1
        lo, hi = min(lo, angle), max(hi, angle)
        t += 0.1
    assert angle == pytest.approx(0.0, abs=1e-9)  # 처음 보던 쪽으로 돌아온다
    assert hi == pytest.approx(-lo)  # 왼쪽·오른쪽 같은 만큼
    assert math.degrees(hi) == pytest.approx(17.2, abs=1.0)


def test_no_show_moves_sideways():
    for _, steps in SHOWS.values():
        assert all(step.vy == 0.0 for step in steps)


# ── 멈춘 뒤 팔 접기 (2026-12-11 실물: 연결 끊김으로 멈추자 팔이 든 채 남음) ──


def _raise_arm(runner: ShowRunner) -> None:
    runner.start("dance", arm_ready=True)
    t = 0.0
    while True:
        tick = runner.update(t)
        if tick.arm_cmd and tick.arm_cmd["name"] == "high":
            return
        t += DT


def test_stop_with_arm_up_folds_after_the_arm_stopped():
    runner = ShowRunner()
    _raise_arm(runner)
    assert runner.stop() is True
    assert runner.fold_pending
    assert runner.on_arm_status("working", "show-1", "") is None  # 아직 멈추는 중
    fold = runner.on_arm_status("done", "show-1", "stopped")  # 팔이 멈췄다 → 접기
    assert fold is not None and fold["name"] == "fold" and fold["id"].startswith(ARM_ID_PREFIX)
    assert runner.on_arm_status("ready", None, "") is None  # 접는 중에는 또 안 보냄
    assert runner.on_arm_status("done", fold["id"], "pose_ok") is None
    assert not runner.fold_pending


def test_fold_is_retried_when_the_arm_refuses():
    runner = ShowRunner()
    _raise_arm(runner)
    runner.stop()
    first = runner.on_arm_status("done", None, "stopped")
    assert runner.on_arm_status("done", first["id"], "failed") is None  # busy 등으로 거절
    again = runner.on_arm_status("ready", None, "")
    assert again is not None and again["id"] != first["id"]
    runner.on_arm_status("done", again["id"], "failed")
    last = runner.on_arm_status("ready", None, "")
    runner.on_arm_status("done", last["id"], "failed")
    assert runner.on_arm_status("ready", None, "") is None  # FOLD_TRIES(3)번까지만
    assert not runner.fold_pending


def test_cancel_fold_leaves_the_arm_as_it_is():
    # 🛑 강제 정지·낙상 확인은 팔을 접지 않는다
    runner = ShowRunner()
    _raise_arm(runner)
    runner.stop()
    runner.cancel_fold()
    assert runner.on_arm_status("done", None, "stopped") is None


def test_stop_without_arm_up_does_not_fold():
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    runner.update(0.0)  # 실룩 중
    assert runner.stop() is False
    assert runner.on_arm_status("ready", None, "") is None


def test_silent_raised_arm_is_folded_when_it_speaks_again():
    runner = ShowRunner()
    runner.start("dance", arm_ready=True)
    run(runner, 60, arm_answer_s=None)  # 팔이 답을 안 해 재롱이 끝남
    fold = runner.on_arm_status("ready", None, "")
    assert fold is not None and fold["name"] == "fold"


def test_look_back_turns_left_then_right_by_the_same_amount():
    left, right = show._look_back("휙")
    assert left.wz == -right.wz == show.SPIN_WZ
    assert left.duration_s == right.duration_s
    assert math.degrees(left.wz * left.duration_s) == pytest.approx(92, abs=2)


@pytest.mark.parametrize("name", list(SHOWS))
def test_wheel_steps_follow_the_music_beat(name):
    # 바퀴 칸 길이와 방향 바꾸는 간격이 박(0.4초)의 배수라 음악에 맞는다
    for step in SHOWS[name][1]:
        if step.arm is None and step.duration_s < show.FULL_TURN_S:
            beats = step.duration_s / show.BEAT_S
            assert beats == pytest.approx(round(beats)), step.label
            if step.half_s:
                assert step.half_s / show.BEAT_S == pytest.approx(round(step.half_s / show.BEAT_S))


@pytest.mark.parametrize("name", list(SHOWS))
def test_arm_dance_steps_match_the_arm_service_rules(name):
    # 팔 서비스 dance 규칙 (arm/arm_service.py): 아는 동작, beats는 8의 배수, 동작 수 × beats ≤ 64.
    # 칸 시간은 춤 길이라, 그 시간 + ARM_WAIT_S 안에 답이 없을 때만 팔 응답 없음으로 본다
    for step in SHOWS[name][1]:
        arm = step.arm or {}
        if arm.get("cmd") != "dance":
            continue
        assert set(arm["moves"]) <= {"hello", "wave", "groove"}
        assert arm["beats"] % 8 == 0 and len(arm["moves"]) * arm["beats"] <= 64
        beats = len(arm["moves"]) * arm["beats"]
        assert step.duration_s == pytest.approx(beats * 60 / arm["bpm"])
        assert step.vy == step.wz == 0.0  # 팔 춤 동안 바퀴는 서 있다


def test_greeting_comes_last_in_the_arm_dance():
    # 2026-12-11 사용자 결정: 인사는 춤 추고 마지막에, 정면에서 (hello는 받침 0°, arm 테스트가 확인)
    dances = [s.arm for s in show.DANCE if s.arm and s.arm["cmd"] == "dance"]
    assert dances and dances[-1]["moves"][-1] == "hello"


# ── 재롱 2 (2026-12-15) ───────────────────────────────


def test_dance2_with_arm_spins_then_dances_and_bows_last():
    runner = ShowRunner()
    runner.start("dance2", arm_ready=True)
    end, outs, arms, cues, lost = run(runner, 60)
    assert end is not None and not runner.active and lost == []
    assert outs[0][1] == (0.0, 0.0, show.SPIN_WZ)  # 빙글로 시작
    assert [a["cmd"] for a in arms] == ["pose", "pan", "dance", "pose"]
    assert arms[2]["moves"] == ["groove", "wave", "hello"]  # 재롱 1과 다른 순서, 끝은 꾸벅
    assert cues == ["실룩실룩", "팔 번쩍", "팔 춤"]
    x, y, a = integrate(outs)
    assert x == 0.0 and y == pytest.approx(0.0, abs=0.01)
    turns = a / (2 * math.pi)
    assert turns == pytest.approx(round(turns), abs=0.03)  # 한 바퀴 돌아 처음 보던 쪽


def test_dance2_is_about_twenty_six_seconds_with_a_real_arm():
    runner = ShowRunner()
    runner.start("dance2", arm_ready=True)
    end, _, arms, _, _ = run(runner, 60, arm_answer_s=3.6, pan_answer_s=0.2)
    assert [a["cmd"] for a in arms] == ["pose", "pan", "dance", "pose"]
    assert end == pytest.approx(show.DANCE2_TARGET_S, abs=1.5)


def test_dance2_without_arm_is_wheels_only():
    runner = ShowRunner()
    runner.start("dance2", arm_ready=False)
    end, _, arms, _, _ = run(runner, 30)
    assert arms == []
    assert end == pytest.approx(wheel_plan(show.DANCE2)[0], abs=0.3)


@pytest.mark.parametrize("steps", [show.DANCE, show.DANCE2])
def test_both_dances_end_with_the_bow_then_fold(steps):
    # 2026-12-15 사용자 결정: 마무리는 꾸벅 인사 → 팔 접기로 끝 (뒤에 바퀴 동작 없음)
    assert steps[-1].arm == show.ARM_FOLD
    assert steps[-2].arm["cmd"] == "dance" and steps[-2].arm["moves"][-1] == "hello"


@pytest.mark.parametrize("steps", [show.DANCE, show.DANCE2])
def test_base_turns_to_front_after_raise_before_the_arm_dance(steps):
    # #333: 강제 정지로 받침이 돌아간 채 시작하면 팔 춤 첫 칸에서 받침이 휙 돌았다.
    # 팔을 든 다음, 춤 전에 받침만 정면(0°)으로 천천히 돌린다 (바퀴는 서 있음)
    arms = [s for s in steps if s.arm is not None]
    names = [s.arm.get("name") or s.arm["cmd"] for s in arms]
    assert names[:3] == ["high", "pan", "dance"]
    center = arms[1]
    assert center.arm == show.ARM_CENTER == {"cmd": "pan", "pan_deg": 0}
    assert center.wz == center.vy == 0.0 and not center.cue
