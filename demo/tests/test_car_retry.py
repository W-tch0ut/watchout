"""데모 차 🔁 다시 하기 (#269): 멈춘 까닭을 보내고, retry 로 멈춘 일을 처음부터 다시 한다."""

from __future__ import annotations

import argparse
import json

import pytest

from demo import protocol
from demo.tests.test_car_fall import FakeClient, democar


class NoTimer:
    """데모 차가 몇 초 뒤 '끝남'을 알리는 타이머 대신: 시험에서 직접 부른다."""

    def __init__(self, _s, _fn) -> None:
        pass

    def start(self) -> None:
        pass


def make_car(stop_reason: str | None, monkeypatch: pytest.MonkeyPatch) -> democar.DemoCar:
    monkeypatch.setattr(democar.threading, "Timer", NoTimer)
    args = argparse.Namespace(
        id="demo-car", vision="deny", port=1883, video=False, blocked_ahead=False,
        stop_reason=stop_reason,
    )  # fmt: skip
    car = democar.DemoCar(args, {"user": {}, "emergency_number": "119"})
    car.client = FakeClient()
    return car


def statuses(car: democar.DemoCar) -> list[dict]:
    topic = protocol.status_topic("demo-car")
    return [json.loads(p) for t, p in car.client.published if t == topic]


def command(text: str) -> protocol.Command:
    cmd = protocol.parse_command(text)
    assert cmd is not None
    return cmd


APPROACH = '{"cmd":"approach","target":"user","source":"button","ts":1}'


def test_stop_reason_offers_retry_and_retry_runs_the_same_task_again(monkeypatch):
    car = make_car("obstacle", monkeypatch)
    car._handle_command(command(APPROACH))
    car._done_moving()
    stopped = statuses(car)[-1]
    assert stopped["state"] == "stopped"
    assert stopped["reason"] == "obstacle" and stopped["retry"] is True

    car._handle_command(command(protocol.retry(ts=2)))
    again = statuses(car)[-1]
    assert again["state"] == "moving"
    assert again["msg"] == protocol.describe("approach", {"target": "user"})


def test_reasons_the_car_cannot_retry_say_so(monkeypatch):
    car = make_car("estop", monkeypatch)
    car._handle_command(command(APPROACH))
    car._done_moving()
    assert statuses(car)[-1]["retry"] is False


def test_stop_by_person_forgets_the_task(monkeypatch):
    car = make_car("obstacle", monkeypatch)
    car._handle_command(command(APPROACH))
    car._handle_command(command('{"cmd":"stop","source":"button"}'))
    car._handle_command(command(protocol.retry()))
    last = statuses(car)[-1]
    assert last["state"] == "idle" and last["retry"] is False


def test_finished_task_is_not_retried_and_old_status_shape_is_kept(monkeypatch):
    car = make_car(None, monkeypatch)
    car._handle_command(command(APPROACH))
    car._done_moving()
    done = statuses(car)[-1]
    assert done == {"state": "idle", "msg": "대기 중"}  # 까닭·retry 없음 = 옛 모양
    car._handle_command(command(protocol.retry()))
    assert statuses(car)[-1]["retry"] is False
