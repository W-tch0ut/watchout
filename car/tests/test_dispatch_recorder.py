"""출동 영상 녹화 테스트 (#199). 카메라·OpenCV 대신 가짜 시계·가짜 녹화기를 쓴다."""

import os
from pathlib import Path

import numpy as np
import pytest

from car.dispatch_recorder import (
    FRAME_INTERVAL_S,
    MAX_CLIP_S,
    MAX_REPEAT,
    OUTBOX_KEEP_S,
    TAIL_AFTER_RESULT_S,
    ClipPlan,
    DispatchRecorder,
    clip_name,
)

WALL_START = 1796707959.0  # 2026-12-08 14:32:39 한국 시간


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class FakeWriter:
    """쓴 화면 수만 세고, 닫을 때 파일을 만든다 (진짜 MP4처럼)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.frames = 0
        path.write_bytes(b"")

    def write(self, frame: np.ndarray) -> None:
        self.frames += 1
        with self.path.open("ab") as f:
            f.write(b"x")

    def close(self) -> None:
        pass


def copy_finalize(src: Path, dst: Path) -> bool:
    dst.write_bytes(src.read_bytes())
    return True


def no_stamp(frame: np.ndarray, _wall: float) -> np.ndarray:
    return frame


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def recorder(tmp_path, clock):
    return DispatchRecorder(
        tmp_path,
        open_writer=FakeWriter,
        finalize=copy_finalize,
        clock=clock,
        wall=lambda: WALL_START + clock.now,
        stamp=no_stamp,
    )


FRAME = np.zeros((4, 4, 3), dtype=np.uint8)


def record_for(recorder, clock, seconds: float) -> None:
    """0.1초마다 화면을 넣고 tick을 부른다."""
    steps = round(seconds / FRAME_INTERVAL_S)
    for _ in range(steps):
        clock.now += FRAME_INTERVAL_S
        recorder.add_frame(FRAME)
        recorder.tick()


# ---------- 시간 판단 ----------


def test_plan_ends_30_seconds_after_the_result():
    plan = ClipPlan(started_at=0.0)
    plan.on_result(20.0, confirmed=True)
    assert not plan.is_over(20.0 + TAIL_AFTER_RESULT_S - 0.1)
    assert plan.is_over(20.0 + TAIL_AFTER_RESULT_S)


def test_plan_stops_at_five_minutes_even_without_a_result():
    plan = ClipPlan(started_at=0.0)
    assert not plan.is_over(MAX_CLIP_S - 0.1)
    assert plan.is_over(MAX_CLIP_S)
    assert not plan.keep  # 결과 없이 끝난 영상은 남기지 않는다


def test_plan_keeps_only_a_confirmed_result_and_trusts_the_first_one():
    plan = ClipPlan(started_at=0.0)
    plan.on_result(5.0, confirmed=True)
    plan.on_result(6.0, confirmed=False)
    assert plan.keep and plan.result_at == 5.0


def test_clip_name_uses_korean_time():
    assert clip_name(WALL_START) == "dispatch_20261208-143239.mp4"


# ---------- 녹화 ----------


def test_confirmed_clip_goes_to_outbox_and_leaves_no_work_file(recorder, clock):
    recorder.start()
    record_for(recorder, clock, 10.0)
    recorder.on_result(confirmed=True)
    record_for(recorder, clock, TAIL_AFTER_RESULT_S - 1.0)
    assert recorder.active

    clock.now += 1.01  # 0.1초씩 더한 소수 오차를 넘게
    outcome = recorder.tick()

    assert outcome is not None and outcome.kept
    assert outcome.path is not None and outcome.path.parent == recorder.outbox_dir
    assert outcome.frames == pytest.approx(10 * (10 + TAIL_AFTER_RESULT_S - 1), abs=2)
    assert list(recorder.work_dir.iterdir()) == []
    assert not recorder.active


def test_not_confirmed_clip_is_deleted_right_away(recorder, clock):
    recorder.start()
    record_for(recorder, clock, 5.0)
    recorder.on_result(confirmed=False)
    record_for(recorder, clock, TAIL_AFTER_RESULT_S + 0.5)

    assert not recorder.active
    assert list(recorder.work_dir.iterdir()) == []
    assert list(recorder.outbox_dir.iterdir()) == []


def test_clip_without_result_is_deleted_after_five_minutes(recorder, clock):
    recorder.start()
    record_for(recorder, clock, MAX_CLIP_S + 0.5)

    assert not recorder.active
    assert list(recorder.outbox_dir.iterdir()) == []


def test_confirmed_clip_without_any_frame_keeps_nothing(recorder, clock):
    recorder.start()  # 팔 카메라가 꺼져 있어 화면이 하나도 안 옴
    recorder.on_result(confirmed=True)
    clock.now += TAIL_AFTER_RESULT_S
    outcome = recorder.tick()

    assert outcome is not None and not outcome.kept and outcome.frames == 0
    assert list(recorder.outbox_dir.iterdir()) == []


def test_frames_are_limited_to_ten_per_second(recorder, clock):
    recorder.start()
    written = 0
    for _ in range(30):  # 1초에 30장이 와도
        clock.now += 1.0 / 30
        written += recorder.add_frame(FRAME)
    assert written == pytest.approx(10, abs=1)


def test_frames_are_ignored_when_not_recording(recorder):
    assert not recorder.add_frame(FRAME)


def test_each_frame_gets_the_wall_clock_stamp(tmp_path, clock):
    stamped = []

    def remember(frame, wall):
        stamped.append(wall)
        return frame

    rec = DispatchRecorder(
        tmp_path,
        open_writer=FakeWriter,
        finalize=copy_finalize,
        clock=clock,
        wall=lambda: WALL_START + clock.now,
        stamp=remember,
    )
    rec.start()
    record_for(rec, clock, 0.3)
    assert stamped == pytest.approx([WALL_START + 100.1, WALL_START + 100.2, WALL_START + 100.3])


def test_new_fall_finishes_the_previous_clip_first(recorder, clock):
    recorder.start()
    record_for(recorder, clock, 2.0)
    recorder.on_result(confirmed=True)
    record_for(recorder, clock, 5.0)

    previous = recorder.start()

    assert previous is not None and previous.kept
    assert recorder.active


def test_close_finishes_a_clip_in_progress(recorder, clock):
    recorder.start()
    record_for(recorder, clock, 1.0)
    outcome = recorder.close()
    assert outcome is not None and not outcome.kept
    assert list(recorder.work_dir.iterdir()) == []


def test_finalize_failure_still_keeps_the_video(tmp_path, clock):
    rec = DispatchRecorder(
        tmp_path,
        open_writer=FakeWriter,
        finalize=lambda src, dst: False,
        clock=clock,
        wall=lambda: WALL_START + clock.now,
        stamp=no_stamp,
    )
    rec.start()
    record_for(rec, clock, 1.0)
    rec.on_result(confirmed=True)
    clock.now += TAIL_AFTER_RESULT_S
    outcome = rec.tick()
    assert outcome is not None and outcome.kept and outcome.path.exists()


# ---------- 남은 파일 지우기 ----------


def test_leftover_work_files_are_deleted_on_start(tmp_path, clock):
    work = tmp_path / "work"
    work.mkdir()
    (work / "dispatch_old.mp4").write_bytes(b"x")
    DispatchRecorder(tmp_path, open_writer=FakeWriter, clock=clock)
    assert list(work.iterdir()) == []


def test_outbox_clips_older_than_a_day_are_deleted(tmp_path, clock):
    now_wall = WALL_START
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    old = outbox / "dispatch_old.mp4"
    fresh = outbox / "dispatch_fresh.mp4"
    for path in (old, fresh):
        path.write_bytes(b"x")
    os.utime(old, (now_wall - OUTBOX_KEEP_S - 1, now_wall - OUTBOX_KEEP_S - 1))
    os.utime(fresh, (now_wall - 60, now_wall - 60))

    DispatchRecorder(tmp_path, open_writer=FakeWriter, clock=clock, wall=lambda: now_wall)

    assert not old.exists() and fresh.exists()


def test_abandon_drops_even_a_confirmed_clip(recorder, clock):
    recorder.start()
    record_for(recorder, clock, 1.0)
    recorder.on_result(confirmed=True)
    outcome = recorder.abandon()
    assert outcome is not None and not outcome.kept
    assert not recorder.active
    assert list(recorder.work_dir.iterdir()) == [] and list(recorder.outbox_dir.iterdir()) == []
    assert recorder.abandon() is None


def test_late_frames_are_repeated_so_the_video_keeps_real_time(recorder, clock):
    recorder.start()
    for _ in range(8):  # 1초에 8장만 와도 (2026-12-08 실물)
        clock.now += 1 / 8
        recorder.add_frame(FRAME)
    recorder.on_result(confirmed=True)
    clock.now += TAIL_AFTER_RESULT_S
    outcome = recorder.tick()
    assert outcome is not None and outcome.frames == 11  # 0~1초 = 칸 0~10


def test_a_long_camera_gap_is_filled_only_up_to_the_limit(recorder, clock):
    recorder.start()
    clock.now += 60.0  # 카메라가 1분 동안 안 옴
    recorder.add_frame(FRAME)
    recorder.on_result(confirmed=True)
    clock.now += TAIL_AFTER_RESULT_S
    outcome = recorder.tick()
    assert outcome is not None and outcome.frames == MAX_REPEAT
