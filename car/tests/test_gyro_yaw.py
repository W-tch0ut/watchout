"""gyro_yaw 테스트. 가짜 자이로 값으로 확인한다."""

import pytest

from car.gyro_yaw import GyroYaw


def test_no_data_gives_none():
    assert GyroYaw().rate(1.0, moving=True) is None


def test_old_data_gives_none():
    gyro = GyroYaw(max_age_s=0.2)
    gyro.on_imu(0.5, stamp=1.0)
    assert gyro.rate(1.1, moving=True) == pytest.approx(0.5)
    assert gyro.rate(1.5, moving=True) is None  # 끊겼다 → 보낸 속도로 돌아간다


def test_stationary_learns_bias_and_returns_zero():
    gyro = GyroYaw(bias_alpha=0.5)
    for i in range(20):
        gyro.on_imu(0.01, stamp=i * 0.1)
        assert gyro.rate(i * 0.1, moving=False) == 0.0
    assert gyro.bias == pytest.approx(0.01, abs=1e-5)
    # 움직일 때는 치우침을 뺀다
    gyro.on_imu(1.01, stamp=2.0)
    assert gyro.rate(2.0, moving=True) == pytest.approx(1.0, abs=1e-4)


def test_bias_is_not_learned_while_moving():
    gyro = GyroYaw(bias_alpha=1.0)
    gyro.on_imu(1.0, stamp=0.0)
    gyro.rate(0.0, moving=True)
    assert gyro.bias == 0.0


def test_sign_flips_mounting_direction():
    gyro = GyroYaw(sign=-1.0)
    gyro.on_imu(0.3, stamp=0.0)
    assert gyro.rate(0.0, moving=True) == pytest.approx(-0.3)


@pytest.mark.parametrize(
    "kw", [{"sign": 0.0}, {"sign": 2.0}, {"max_age_s": 0}, {"bias_alpha": 0}, {"bias_alpha": 1.5}]
)
def test_bad_settings_rejected(kw):
    with pytest.raises(ValueError):
        GyroYaw(**kw)


def _turn(gyro: GyroYaw, raw: float, commanded: float, ticks: int, start: float = 0.0) -> float:
    t = start
    for _ in range(ticks):
        t += 0.1
        gyro.on_imu(raw, stamp=t)
        gyro.rate(t, moving=True, commanded=commanded)
    return t


def test_reversed_gyro_flips_itself():
    # 왼쪽(+)으로 돌라고 보냈는데 자이로는 계속 − → 차에 거꾸로 붙었다
    gyro = GyroYaw()
    _turn(gyro, raw=-0.5, commanded=0.5, ticks=10)
    assert gyro.flipped and gyro.sign == -1.0
    gyro.on_imu(-0.5, stamp=2.0)
    assert gyro.rate(2.0, moving=True, commanded=0.5) == pytest.approx(0.5)


def test_correct_gyro_is_kept_and_checked_once():
    gyro = GyroYaw()
    t = _turn(gyro, raw=0.5, commanded=0.5, ticks=10)
    # 확인이 끝난 뒤에는 (바퀴가 헛돌아) 반대로 나와도 뒤집지 않는다
    _turn(gyro, raw=-0.5, commanded=0.5, ticks=20, start=t)
    assert not gyro.flipped and gyro.sign == 1.0


def test_small_turns_do_not_vote():
    gyro = GyroYaw()
    _turn(gyro, raw=-0.05, commanded=0.1, ticks=50)  # 직진 중 살짝 꺾기
    assert not gyro.flipped


def test_unchecked_gyro_is_not_used_for_big_turns():
    gyro = GyroYaw()
    gyro.on_imu(0.5, stamp=0.0)
    assert gyro.rate(0.0, moving=True, commanded=0.5) is None  # 아직 부호 확인 중
    assert gyro.rate(0.0, moving=True, commanded=0.0) == pytest.approx(0.5)  # 직진 중은 쓴다
