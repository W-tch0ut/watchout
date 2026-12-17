"""link_guard 테스트: 폰 편지·와이파이가 끊기면 한 번 알린다."""

import pytest

from car.link_guard import (
    HOME_AFTER_LOST_S,
    LinkGuard,
    LinkHomeTimer,
    home_message,
    lost_message,
    read_wifi_up,
)


def test_never_seen_phone_is_not_judged():
    guard = LinkGuard(timeout_s=12.0)
    assert guard.check(100.0) is None  # 시험 도구로 직접 움직일 때 방해하지 않는다
    assert not guard.lost


def test_phone_silence_is_reported_once_then_back():
    guard = LinkGuard(timeout_s=12.0)
    guard.on_alive(0.0)
    assert guard.check(12.0) is None  # 편지 두 번 빠짐까지는 기다린다
    assert guard.check(12.1) == "phone"
    assert guard.check(13.0) is None  # 한 번만 알린다
    assert guard.lost
    guard.on_alive(20.0)
    assert guard.check(20.0) == "back"
    assert not guard.lost


def test_one_second_letters_stop_after_eight_seconds():
    """새 폰 앱은 1초마다 every_ms=1000 → 8초 조용하면 끊김 (#298, 전에는 3초)."""
    guard = LinkGuard()
    guard.on_alive(0.0, every_s=1.0)
    assert guard.check(3.1) is None  # 예전 기준(3초)으로는 이제 끊김이 아니다
    assert guard.check(8.0) is None
    assert guard.check(8.1) == "phone"


def test_min_timeout_is_between_five_and_ten_seconds():
    """사용자 결정(#298): 넉넉히 5초 이상 10초 이하."""
    assert 5.0 <= LinkGuard().wait_for(1.0) <= 10.0


def test_old_phone_without_interval_keeps_twelve_seconds():
    guard = LinkGuard()
    guard.on_alive(0.0)  # 예전 앱: every_ms 없음 (5초마다)
    assert guard.check(11.9) is None
    assert guard.check(12.1) == "phone"


def test_any_phone_still_there_is_enough():
    """새 폰(1초)이 끊겨도 예전 폰이 아직 붙어 있으면 끊김 아님."""
    guard = LinkGuard()
    guard.on_alive(0.0)  # 예전 폰 → 12초까지
    guard.on_alive(1.0, every_s=1.0)  # 새 폰 → 9초까지
    assert guard.check(11.9) is None  # 새 폰은 9초에 끊겼지만 예전 폰이 12초까지 있다
    assert guard.check(12.1) == "phone"
    assert guard.wait_for(0.2) == 8.0  # 아주 짧아도 8초는 기다린다
    assert guard.wait_for(5.0) == 15.0  # 느린 편지는 간격 × 3


def test_wifi_down_is_lost_at_once():
    guard = LinkGuard()
    guard.on_wifi(False)
    assert guard.check(0.0) == "wifi"
    guard.on_wifi(None)  # 모르면 그대로
    assert guard.check(1.0) is None
    guard.on_wifi(True)
    assert guard.check(2.0) == "back"


def test_read_wifi_up(tmp_path):
    f = tmp_path / "operstate"
    f.write_text("up\n")
    assert read_wifi_up(f) is True
    f.write_text("down\n")
    assert read_wifi_up(f) is False
    assert read_wifi_up(tmp_path / "none") is None


def test_messages_and_bad_timeout():
    assert "와이파이" in lost_message("wifi")
    assert "폰" in lost_message("phone")
    with pytest.raises(ValueError):
        LinkGuard(timeout_s=0)


def test_home_timer_waits_ten_seconds_after_lost():
    timer = LinkHomeTimer()
    assert HOME_AFTER_LOST_S == 10.0
    assert not timer.due(100.0)  # 끊긴 적 없으면 안 감
    timer.on_lost(100.0)
    assert timer.pending
    assert not timer.due(109.9)  # 먼저 서서 기다린다
    assert timer.due(110.0)
    assert timer.due(115.0)  # 지금 못 가면(낙상 확인 중 등) 다음 확인 때도 True


def test_home_timer_forgets_when_link_comes_back():
    timer = LinkHomeTimer(delay_s=10.0)
    timer.on_lost(0.0)
    timer.clear()  # 10초 안에 다시 붙음
    assert not timer.pending
    assert not timer.due(30.0)


def test_home_timer_restarts_on_new_loss():
    timer = LinkHomeTimer(delay_s=10.0)
    timer.on_lost(0.0)
    timer.clear()
    timer.on_lost(20.0)  # 다시 끊기면 그때부터 센다
    assert not timer.due(29.0)
    assert timer.due(30.0)


def test_home_message_and_bad_delay():
    assert "와이파이" in home_message("wifi")
    assert "집" in home_message("phone")
    with pytest.raises(ValueError):
        LinkHomeTimer(delay_s=0)
