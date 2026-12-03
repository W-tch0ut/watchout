"""auto_home 테스트. 시각 숫자만 넣어 '일이 끝나면 집으로' 규칙을 확인한다."""

import pytest

from car.auto_home import AutoHome


def ready(auto: AutoHome, now: float, **kw) -> bool:
    args = {"idle": True, "docked": False, "home_seen": True} | kw
    return auto.should_go_home(now, **args)


def test_goes_home_after_quiet_delay():
    auto = AutoHome(delay_s=20)
    auto.note_busy(100.0)  # 마지막으로 일한 때
    assert not ready(auto, 119.9)
    assert ready(auto, 120.0)


def test_not_before_any_work():
    auto = AutoHome(delay_s=20)
    assert not ready(auto, 1000.0)  # 켠 자리에 그대로 있다


@pytest.mark.parametrize(
    "kw", [{"idle": False}, {"docked": True}, {"home_seen": False}], ids=["busy", "home", "nohouse"]
)
def test_conditions_block_return(kw):
    auto = AutoHome(delay_s=1)
    auto.note_busy(0.0)
    assert not ready(auto, 10.0, **kw)


def test_emergency_hold_until_user_command():
    auto = AutoHome(delay_s=1)
    auto.note_busy(0.0)
    auto.hold("emergency")
    assert auto.held and auto.hold_reason == "emergency"
    assert not ready(auto, 100.0)
    auto.on_user_command(200.0)
    assert not auto.held
    assert not ready(auto, 200.5)  # 명령이 오면 다시 처음부터 센다
    assert ready(auto, 201.0)


def test_departed_resets_countdown():
    auto = AutoHome(delay_s=1)
    auto.note_busy(0.0)
    assert ready(auto, 5.0)
    auto.on_departed()
    assert not ready(auto, 50.0)


def test_zero_delay_disables():
    auto = AutoHome(delay_s=0)
    auto.note_busy(0.0)
    assert not auto.enabled
    assert not ready(auto, 100.0)


def test_negative_delay_rejected():
    with pytest.raises(ValueError):
        AutoHome(delay_s=-1)
