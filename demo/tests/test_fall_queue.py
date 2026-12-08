"""fall_queue 테스트: 낙상 확인 중에 온 낙상 의심 고르기."""

from demo.fall_queue import keep_waiting
from demo.protocol import FallEvent


def ev(ts: int, source: str) -> FallEvent:
    return FallEvent(ts=ts, impact_g=2.0, source=source)


def test_first_one_waits():
    assert keep_waiting(None, ev(1, "check")) == ev(1, "check")


def test_real_fall_replaces_check():
    assert keep_waiting(ev(1, "check"), ev(2, "samsung")) == ev(2, "samsung")


def test_check_does_not_replace_real_fall():
    assert keep_waiting(ev(1, "sensor"), ev(2, "check")) == ev(1, "sensor")


def test_newer_of_same_kind_wins():
    assert keep_waiting(ev(1, "sensor"), ev(2, "samsung")) == ev(2, "samsung")
    assert keep_waiting(ev(1, "check"), ev(2, "check")) == ev(2, "check")
