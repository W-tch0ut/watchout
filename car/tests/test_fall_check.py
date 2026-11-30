"""낙상 확인 흐름 테스트 (#82). 차·카메라·MQTT 대신 가짜 함수와 작은 가짜 사진을 쓴다."""

import json

import numpy as np
import pytest

from car.fall_check import (
    MSG_CONFIRMED,
    DemoJudge,
    FallCheckSteps,
    bgr_from_buffer,
    describe_result,
    encode_small_jpeg,
    is_moving,
    run_fall_check,
)
from demo.protocol import FallEvent

EVENT = FallEvent(ts=1795000000123, impact_g=3.4, source="sensor")


def gray_frame(value: int) -> np.ndarray:
    return np.full((48, 64, 3), value, dtype=np.uint8)


class Recorder:
    def __init__(self, frames, jpeg=b"\xff\xd8fake"):
        self.frames = list(frames)
        self.calls = []
        self.results = []
        self.jpeg = jpeg

    def steps(self):
        return FallCheckSteps(
            status=lambda state, msg: self.calls.append(("status", state)),
            approach=lambda: self.calls.append(("approach",)),
            capture=lambda: self.frames.pop(0) if self.frames else None,
            sleep=lambda s: self.calls.append(("sleep", s)),
            publish_result=self.results.append,
            encode_photo=lambda frame: self.jpeg,
        )


def test_confirmed_sends_photo_moving_and_echoes_event():
    rec = Recorder([gray_frame(100), gray_frame(100)])
    payload = json.loads(run_fall_check(EVENT, DemoJudge("auto"), rec.steps()))
    assert payload["confirmed"] is True
    assert payload["msg"] == MSG_CONFIRMED
    assert payload["ts"] == EVENT.ts and payload["impact_g"] == EVENT.impact_g
    assert payload["moving"] is False
    assert "photo_b64" in payload
    assert rec.results and json.loads(rec.results[0]) == payload


def test_order_approach_then_check_then_idle():
    rec = Recorder([gray_frame(100), gray_frame(100)])
    run_fall_check(EVENT, DemoJudge("auto"), rec.steps())
    states = [c[1] for c in rec.calls if c[0] == "status"]
    assert states == ["moving", "checking", "idle"]
    assert rec.calls.index(("approach",)) < rec.calls.index(("status", "checking"))


def test_not_fallen_sends_no_photo_or_moving():
    rec = Recorder([gray_frame(100), gray_frame(100)])
    payload = json.loads(run_fall_check(EVENT, DemoJudge("deny"), rec.steps()))
    assert payload["confirmed"] is False
    assert payload["ts"] == EVENT.ts
    assert "photo_b64" not in payload and "moving" not in payload


def test_no_camera_still_answers_without_photo():
    rec = Recorder([])
    payload = json.loads(run_fall_check(EVENT, DemoJudge("auto"), rec.steps()))
    assert payload["confirmed"] is True
    assert "photo_b64" not in payload and "moving" not in payload


def test_idle_status_even_if_step_fails():
    rec = Recorder([])
    steps = rec.steps()

    def broken():
        raise RuntimeError("motor")

    steps.approach = broken
    with pytest.raises(RuntimeError):
        run_fall_check(EVENT, DemoJudge("auto"), steps)
    assert rec.calls[-1] == ("status", "idle")


def test_ask_judge_reads_answer():
    assert DemoJudge("ask", ask=lambda _: "y").judge(None) is True
    assert DemoJudge("ask", ask=lambda _: "n").judge(None) is False
    with pytest.raises(ValueError):
        DemoJudge("maybe")


def test_is_moving():
    still = gray_frame(100)
    assert not is_moving(still, still.copy())
    moved = still.copy()
    moved[10:30, 10:30] = 220  # 화면의 일부가 크게 바뀜
    assert is_moving(still, moved)
    noisy = (still.astype(int) + 3).astype(np.uint8)  # 작은 밝기 흔들림은 움직임이 아님
    assert not is_moving(still, noisy)


def test_bgr_from_buffer_with_padding_and_rgb():
    width, height, step = 2, 2, 8  # 줄마다 2바이트 여유
    rows = [bytes([1, 2, 3, 4, 5, 6, 0, 0]), bytes([7, 8, 9, 10, 11, 12, 0, 0])]
    data = b"".join(rows)
    bgr = bgr_from_buffer(data, width, height, step, "bgr8")
    assert bgr.shape == (2, 2, 3)
    assert bgr[1, 1].tolist() == [10, 11, 12]
    rgb = bgr_from_buffer(data, width, height, step, "rgb8")
    assert rgb[0, 0].tolist() == [3, 2, 1]
    with pytest.raises(ValueError):
        bgr_from_buffer(data, width, height, step, "mono8")
    with pytest.raises(ValueError):
        bgr_from_buffer(data[:10], width, height, step, "bgr8")


def test_encode_small_jpeg():
    pytest.importorskip("cv2")
    jpeg = encode_small_jpeg(np.zeros((480, 640, 3), dtype=np.uint8))
    assert jpeg is not None and jpeg[:2] == b"\xff\xd8"
    assert len(jpeg) <= 500 * 1024


def test_describe_result_with_photo():
    payload = json.dumps({"confirmed": True, "moving": False, "photo_b64": "A" * 4096})
    assert describe_result(payload) == "confirmed=True, moving=False, photo=3KB"


def test_describe_result_without_photo():
    # 카메라 컬러 영상이 없으면 사진·움직임이 둘 다 빠진다. 로그로 바로 알 수 있어야 한다.
    payload = json.dumps({"confirmed": True})
    assert describe_result(payload) == "confirmed=True, moving=None, photo=none"
