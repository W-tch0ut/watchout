"""mqtt_login 시험 — 차 MQTT 아이디·비밀번호를 환경변수에서만 읽는지 (#135)"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mqtt_login  # noqa: E402


class _FakeClient:
    def __init__(self):
        self.login = None

    def username_pw_set(self, user, password):
        self.login = (user, password)


def test_nothing_set_means_no_password():
    client = _FakeClient()
    assert mqtt_login.use_mqtt_login(client, {}) is False
    assert client.login is None


def test_car_names_come_first():
    env = {
        "WATCHOUT_MQTT_USER": "car",
        "WATCHOUT_MQTT_PASS": "pw1",
        "MOBILE_ARM_MQTT_USER": "old",
        "MOBILE_ARM_MQTT_PASS": "pw2",
    }
    assert mqtt_login.mqtt_login(env) == ("car", "pw1")


def test_old_arm_names_still_work():
    env = {"MOBILE_ARM_MQTT_USER": "arm", "MOBILE_ARM_MQTT_PASS": "pw"}
    assert mqtt_login.mqtt_login(env) == ("arm", "pw")


def test_pairs_are_not_mixed():
    # 차 이름은 아이디만, 옛 이름은 비밀번호만 → 섞어 쓰지 않고 오류
    env = {"WATCHOUT_MQTT_USER": "car", "MOBILE_ARM_MQTT_PASS": "pw"}
    with pytest.raises(ValueError, match="WATCHOUT_MQTT_PASS"):
        mqtt_login.mqtt_login(env)


def test_error_does_not_show_password():
    with pytest.raises(ValueError) as err:
        mqtt_login.mqtt_login({"WATCHOUT_MQTT_PASS": "secret123"})
    assert "secret123" not in str(err.value)


def test_refused_codes():
    assert mqtt_login.login_refused(4) and mqtt_login.login_refused(135)
    assert not mqtt_login.login_refused(0)
    assert mqtt_login.connect_failed(5) and not mqtt_login.connect_failed(0)
