"""auto_home 테스트. 시각 숫자만 넣어 '일이 끝나면 집으로' 규칙을 확인한다."""

import pytest

from car.auto_home import AUTO_HOME_MESSAGE, AUTO_SEARCH_MESSAGE, AutoHome, departure_message


def work(auto: AutoHome, now: float) -> None:
    """집 자리를 벗어나 일했다 (노드: 바쁨 + 주차 자리 5cm·15° 밖)."""
    auto.note_left_home()
    auto.note_busy(now)


def ready(auto: AutoHome, now: float, **kw) -> bool:
    args = {"idle": True, "docked": False, "marker_on": True} | kw
    return auto.should_go_home(now, **args)


def test_goes_home_after_quiet_delay():
    auto = AutoHome(delay_s=20)
    work(auto, 100.0)  # 마지막으로 일한 때
    assert not ready(auto, 119.9)
    assert ready(auto, 120.0)


def test_not_before_any_work():
    auto = AutoHome(delay_s=20)
    assert not ready(auto, 1000.0)  # 켠 자리에 그대로 있다


@pytest.mark.parametrize(
    "kw", [{"idle": False}, {"docked": True}, {"marker_on": False}], ids=["busy", "home", "off"]
)
def test_conditions_block_return(kw):
    auto = AutoHome(delay_s=1)
    work(auto, 0.0)
    assert not ready(auto, 10.0, **kw)


def test_emergency_hold_until_user_command():
    auto = AutoHome(delay_s=1)
    work(auto, 0.0)
    auto.hold("emergency")
    assert auto.held and auto.hold_reason == "emergency"
    assert not ready(auto, 100.0)
    auto.on_user_command(200.0)
    assert not auto.held
    assert not ready(auto, 200.5)  # 명령이 오면 다시 처음부터 센다
    assert ready(auto, 201.0)


def test_departed_resets_countdown():
    auto = AutoHome(delay_s=1)
    work(auto, 0.0)
    assert ready(auto, 5.0)
    auto.on_departed()
    assert not ready(auto, 50.0)


def test_zero_delay_disables():
    auto = AutoHome(delay_s=0)
    work(auto, 0.0)
    assert not auto.enabled
    assert not ready(auto, 100.0)


def test_negative_delay_rejected():
    with pytest.raises(ValueError):
        AutoHome(delay_s=-1)


def test_goes_even_before_marker_was_seen():
    """어디인지 모르고 켰어도(마커를 아직 못 봄) 자동 복귀는 마커를 찾으러 간다."""
    auto = AutoHome(delay_s=1)
    work(auto, 0.0)
    assert ready(auto, 5.0)  # 집을 아는지는 묻지 않는다
    assert departure_message(home_known=False) == AUTO_SEARCH_MESSAGE
    assert AUTO_SEARCH_MESSAGE == "자동 복귀를 위해 마커를 찾습니다"
    assert departure_message(home_known=True) == AUTO_HOME_MESSAGE


def test_search_failure_is_not_repeated():
    """마커를 못 찾으면(not_found) 노드가 잠금을 건다 → 다음 명령까지 다시 찾으러 가지 않는다."""
    auto = AutoHome(delay_s=1)
    work(auto, 0.0)
    assert ready(auto, 5.0)
    auto.on_departed()
    work(auto, 6.0)  # 찾으며 도는 동안 바쁨
    auto.hold("home_not_found")
    assert not ready(auto, 100.0)


def test_default_delay_is_one_minute():
    """2026-12-17 사용자 결정: 20초 → 1분."""
    auto = AutoHome()
    work(auto, 0.0)
    assert not ready(auto, 59.9)
    assert ready(auto, 60.0)


def test_command_without_moving_does_not_start_countdown():
    """켜자마자 멈춤·스피커 같은 움직이지 않는 명령만 받았으면 켠 자리(집)에 그대로 있다."""
    auto = AutoHome(delay_s=60)
    auto.on_user_command(10.0)
    assert not auto.worked
    assert not ready(auto, 1000.0)
    work(auto, 1000.0)  # 그다음 명령으로 집 자리를 벗어났다
    assert auto.worked
    assert not ready(auto, 1059.0)
    assert ready(auto, 1060.0)


def test_command_while_counting_restarts_countdown():
    auto = AutoHome(delay_s=60)
    work(auto, 0.0)
    auto.on_user_command(50.0)
    assert not ready(auto, 100.0)
    assert ready(auto, 110.0)


def test_worked_stays_after_departure():
    """자동으로 출발해도 '켠 뒤 일했다'는 그대로 (연결 끊김 집 가기 판단에 씀)."""
    auto = AutoHome(delay_s=1)
    assert not auto.worked
    work(auto, 0.0)
    auto.on_departed()
    assert auto.worked


def test_wheel_test_inside_home_spot_is_not_moving():
    """바퀴 시험처럼 집 자리(5cm·15°) 안에서만 움직이면 움직인 것으로 보지 않는다 (2026-12-17)."""
    auto = AutoHome(delay_s=60)
    auto.note_busy(0.0)  # 바퀴는 돌았지만 note_left_home은 안 불림
    assert not auto.worked
    assert not ready(auto, 1000.0)
