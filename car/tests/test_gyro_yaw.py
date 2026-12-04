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
