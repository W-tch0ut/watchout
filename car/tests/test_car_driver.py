"""움직임 → 바퀴 속도 테스트 (#82). 가짜 장애물 판단과 실제 StopPolicy(#80)로 확인한다."""

from dataclasses import dataclass

import pytest

from car.car_driver import CarDriver, Finish
from car.motion import STOP, Motion, MotionKind
from car.obstacle_sensor import ObstacleReading
from car.stop_policy import StopPolicy

FORWARD = Motion(MotionKind.FORWARD, 0.2, 0.0, 5.0, "앞으로")
TURN = Motion(MotionKind.TURN, 0.0, 1.0, 1.5, "왼쪽으로")


@dataclass
class Decision:
    ratio: float
    reason: str


class FakeGate:
    def __init__(self, ratio=1.0, reason="clear"):
        self.decision = Decision(ratio, reason)
        self.resets = 0

    def decide(self, reading, now):
        return self.decision

    def reset(self):
        self.resets += 1


def reading(center_m, stamp):
    return ObstacleReading(stamp, None, center_m, None, 0.0)


def test_idle_sends_zero():
    t = CarDriver(FakeGate()).tick(None, 0.0)
    assert t.is_stop and t.finished is None


def test_forward_uses_gate_ratio():
    gate = FakeGate(ratio=0.5, reason="slow")
    d = CarDriver(gate)
    d.start(FORWARD, 0.0)
    t = d.tick(None, 0.1)
    assert t.linear_x == pytest.approx(0.1)
    assert t.reason == "slow"
    assert gate.resets == 1


def test_stop_beats_running_motion():
    d = CarDriver(FakeGate())
    d.start(FORWARD, 0.0)
    assert d.stop() is FORWARD
    assert d.tick(None, 0.1).is_stop
    assert d.active is None


def test_stop_motion_also_stops():
    d = CarDriver(FakeGate())
    d.start(FORWARD, 0.0)
    d.start(STOP, 0.1)
    assert d.tick(None, 0.2).is_stop


def test_time_limit_ends_motion():
    d = CarDriver(FakeGate())
    d.start(TURN, 0.0)
    assert d.tick(None, 1.0).angular_z == pytest.approx(1.0)
    t = d.tick(None, 1.5)
    assert t.is_stop and t.finished is Finish.TIME_UP and t.motion is TURN
    assert d.tick(None, 1.6).finished is None  # 끝남은 한 번만 알린다


def test_turn_ignores_obstacle_gate():
    d = CarDriver(FakeGate(ratio=0.0, reason="no_data"))
    d.start(TURN, 0.0)
    assert d.tick(None, 0.1).angular_z == pytest.approx(1.0)


def test_blocked_by_obstacle_for_hold_time_finishes():
    d = CarDriver(FakeGate(ratio=0.0, reason="obstacle"), hold_s=1.0)
    d.start(FORWARD, 0.0)
    assert d.tick(None, 0.1).finished is None
    assert d.tick(None, 0.6).finished is None
    t = d.tick(None, 1.1)
    assert t.finished is Finish.BLOCKED and t.is_stop


def test_no_data_stops_but_does_not_count_as_arrived():
    d = CarDriver(FakeGate(ratio=0.0, reason="no_data"), hold_s=1.0)
    d.start(FORWARD, 0.0)
    for now in (0.1, 1.5, 3.0):
        t = d.tick(None, now)
        assert t.is_stop and t.finished is None
    assert d.tick(None, 5.0).finished is Finish.TIME_UP


def test_new_command_replaces_old():
    d = CarDriver(FakeGate())
    d.start(FORWARD, 0.0)
    d.start(TURN, 0.5)
    t = d.tick(None, 0.6)
    assert t.linear_x == 0 and t.angular_z == pytest.approx(1.0)


def test_with_real_stop_policy_slows_and_stops():
    d = CarDriver(StopPolicy(), hold_s=1.0)
    d.start(FORWARD, 0.0)
    assert d.tick(reading(1.0, 0.1), 0.1).linear_x == pytest.approx(0.2)
    assert 0 < d.tick(reading(0.55, 0.2), 0.2).linear_x < 0.2
    assert d.tick(reading(0.35, 0.3), 0.3).is_stop
    assert d.tick(None, 0.4).is_stop  # 카메라 값 없음 → 멈춤


def test_strafe_sends_side_speed_without_obstacle_check():
    gate = FakeGate(ratio=0.0, reason="obstacle")  # 앞이 막혀도 옆걸음은 앞 장애물과 상관없다
    driver = CarDriver(gate)
    driver.start(Motion(MotionKind.STRAFE, 0.0, 0.0, 1.0, "왼쪽", linear_y=0.05), 0.0)

    t = driver.tick(None, 0.5)

    assert t.linear_y == pytest.approx(0.05)
    assert t.linear_x == 0.0
    assert not t.is_stop


def test_forward_without_obstacle_check_ignores_blocking():
    gate = FakeGate(ratio=0.0, reason="obstacle")
    driver = CarDriver(gate)
    near = Motion(MotionKind.FORWARD, 0.05, 0.0, 1.0, "앞으로 5cm", obstacle_check=False)
    driver.start(near, 0.0)

    t = driver.tick(None, 0.5)

    assert t.linear_x == pytest.approx(0.05)
    assert t.finished is None
