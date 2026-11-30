"""stop_policy 테스트. 실제 카메라 대신 코드 안에서 만든 가짜 거리 값을 쓴다."""

import pytest

from car.obstacle_sensor import ObstacleReading
from car.stop_policy import Reason, StopPolicy, StopPolicyConfig

NOW = 100.0


def reading(center_m: float | None, stamp: float = NOW) -> ObstacleReading:
    return ObstacleReading(
        stamp=stamp, left_m=None, center_m=center_m, right_m=None, unknown_ratio=0.99
    )


def test_no_obstacle_is_full_speed():
    decision = StopPolicy().decide(reading(None), NOW)

    assert decision.ratio == 1.0
    assert decision.reason is Reason.CLEAR
    assert not decision.is_stop


def test_far_obstacle_is_full_speed():
    decision = StopPolicy().decide(reading(1.5), NOW)

    assert decision.ratio == 1.0
    assert decision.reason is Reason.CLEAR


@pytest.mark.parametrize("distance", [0.40, 0.30, 0.20])
def test_obstacle_inside_stop_distance_stops(distance):
    decision = StopPolicy().decide(reading(distance), NOW)

    assert decision.is_stop
    assert decision.reason is Reason.OBSTACLE


def test_speed_drops_gradually_between_slow_and_stop_distance():
    policy = StopPolicy()

    near = policy.decide(reading(0.45), NOW)
    middle = policy.decide(reading(0.55), NOW)
    far = policy.decide(reading(0.65), NOW)

    assert near.reason is middle.reason is far.reason is Reason.SLOW
    assert 0.3 < near.ratio < middle.ratio < far.ratio < 1.0
    assert middle.ratio == pytest.approx(0.65)


def test_missing_reading_stops():
    decision = StopPolicy().decide(None, NOW)

    assert decision.is_stop
    assert decision.reason is Reason.NO_DATA


def test_old_reading_stops():
    # 카메라가 멈춰서 0.6초 전 값만 남아 있음
    decision = StopPolicy().decide(reading(1.5, stamp=NOW - 0.6), NOW)

    assert decision.is_stop
    assert decision.reason is Reason.NO_DATA


def test_obstacle_vanishing_after_close_keeps_stopped():
    policy = StopPolicy()
    policy.decide(reading(0.25), NOW)

    # 사각지대(15cm 안)로 들어가서 거리가 안 잡힘
    decision = policy.decide(reading(None, stamp=NOW + 0.1), NOW + 0.1)

    assert decision.is_stop
    assert decision.reason is Reason.BLIND_SPOT


def test_blind_spot_stop_stays_until_obstacle_seen_far_again():
    policy = StopPolicy()
    policy.decide(reading(0.25), NOW)
    policy.decide(reading(None), NOW)

    still = policy.decide(reading(None, stamp=NOW + 5), NOW + 5)
    seen_far = policy.decide(reading(1.0, stamp=NOW + 6), NOW + 6)

    assert still.reason is Reason.BLIND_SPOT
    assert seen_far.reason is Reason.CLEAR


def test_reset_clears_blind_spot_memory():
    policy = StopPolicy()
    policy.decide(reading(0.25), NOW)

    policy.reset()

    assert policy.decide(reading(None), NOW).reason is Reason.CLEAR


def test_obstacle_vanishing_from_far_away_is_clear():
    # 1m 앞 물건을 사람이 치운 경우: 가까이 온 적이 없으니 사각지대가 아니다
    policy = StopPolicy()
    policy.decide(reading(1.0), NOW)

    decision = policy.decide(reading(None), NOW)

    assert decision.reason is Reason.CLEAR


def test_stale_reading_does_not_clear_blind_spot_memory():
    policy = StopPolicy()
    policy.decide(reading(0.25), NOW)

    policy.decide(reading(1.0, stamp=NOW - 1.0), NOW)  # 오래된 값은 무시

    assert policy.decide(reading(None), NOW).reason is Reason.BLIND_SPOT


@pytest.mark.parametrize(
    "kwargs",
    [
        {"stop_distance_m": 0.7, "slow_distance_m": 0.7},
        {"stop_distance_m": 0.0},
        {"min_speed_ratio": 0.0},
        {"min_speed_ratio": 1.5},
        {"blind_distance_m": 0.0},
        {"max_age_s": 0.0},
        {"hold_s": -0.1},
    ],
)
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        StopPolicyConfig(**kwargs)


def test_obstacle_flickering_out_of_path_is_held_briefly():
    # 길 가장자리에 걸친 물병이 사진 한 장에서만 길 밖으로 계산됨 (#97)
    policy = StopPolicy()
    policy.decide(reading(0.42), NOW)

    gone = policy.decide(reading(None, stamp=NOW + 0.2), NOW + 0.2)
    far = policy.decide(reading(1.8, stamp=NOW + 0.25), NOW + 0.25)

    assert gone.reason is Reason.SLOW
    assert far.reason is Reason.SLOW
    assert far.ratio < 0.5


def test_held_obstacle_is_released_after_hold_time():
    policy = StopPolicy()
    policy.decide(reading(0.5), NOW)

    later = policy.decide(reading(None, stamp=NOW + 0.4), NOW + 0.4)

    assert later.reason is Reason.CLEAR


def test_closer_reading_is_never_replaced_by_held_one():
    policy = StopPolicy()
    policy.decide(reading(0.5), NOW)

    closer = policy.decide(reading(0.35, stamp=NOW + 0.1), NOW + 0.1)

    assert closer.reason is Reason.OBSTACLE


def test_far_obstacle_is_not_held():
    policy = StopPolicy()
    policy.decide(reading(0.9), NOW)

    assert policy.decide(reading(None, stamp=NOW + 0.1), NOW + 0.1).reason is Reason.CLEAR


def test_reset_releases_held_obstacle():
    policy = StopPolicy()
    policy.decide(reading(0.45), NOW)

    policy.reset()

    assert policy.decide(reading(None, stamp=NOW + 0.1), NOW + 0.1).reason is Reason.CLEAR
