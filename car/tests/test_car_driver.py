"""움직임 → 바퀴 속도 테스트 (#82). 가짜 장애물 판단과 실제 StopPolicy(#80)로 확인한다."""

import math
from dataclasses import dataclass

import pytest

from car.car_driver import TURN_MIN_SPEED_RAD_S, TURN_SLOW_RAD, CarDriver, Finish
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


# ---------- 회전은 실제로 돈 각도로 멈춘다 (자이로, 2026-12-07) ----------

LEFT_90 = Motion(MotionKind.TURN, 0.0, 1.0, math.pi / 2, "왼쪽으로 90°", angle_rad=math.pi / 2)


def spin(driver, rate_for, start=0.0, step=0.1, until=10.0):
    """0.1초마다 tick. rate_for(보낸 회전 속도) → 자이로가 잰 속도. 끝난 Tick과 보낸 속도들."""
    sent, wz, now = [], 0.0, start
    while now < until:
        now = round(now + step, 6)
        t = driver.tick(None, now, yaw_rate=rate_for(wz))
        if t.finished is not None:
            return t, sent
        wz = t.angular_z
        sent.append(wz)
    raise AssertionError("turn did not finish")


def test_turn_stops_when_gyro_says_the_angle_is_reached():
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)

    t, sent = spin(d, lambda wz: wz)

    assert t.finished is Finish.REACHED and t.is_stop
    assert math.degrees(d.turned_rad) == pytest.approx(90.0, abs=2.5)
    assert sent[0] == pytest.approx(1.0)
    assert sent[-1] == pytest.approx(TURN_MIN_SPEED_RAD_S)  # 끝에서 천천히


def test_turn_slows_only_near_the_end_and_never_below_the_minimum():
    # 팔 배터리를 얹으면 느린 회전에서 바퀴가 덜 돈다 (2026-12-07)
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)

    _, sent = spin(d, lambda wz: wz)

    turned, slow_from = 0.0, None
    for wz in sent:
        if wz < 1.0 and slow_from is None:
            slow_from = turned
        turned += wz * 0.1
    assert math.pi / 2 - slow_from <= TURN_SLOW_RAD
    assert min(sent) == pytest.approx(TURN_MIN_SPEED_RAD_S)


def test_slipping_wheels_turn_longer_instead_of_stopping_short():
    # 바퀴가 미끄러져 보낸 속도의 70%만 돈다 → 시간만 보면 63°에서 멈췄을 것
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)

    t, sent = spin(d, lambda wz: 0.7 * wz)

    assert t.finished is Finish.REACHED
    assert math.degrees(d.turned_rad) == pytest.approx(90.0, abs=2.5)
    assert len(sent) * 0.1 > LEFT_90.duration_s


def test_right_turn_uses_negative_angle():
    right_30 = Motion(MotionKind.TURN, 0.0, -1.0, math.pi / 6, "오른쪽", angle_rad=-math.pi / 6)
    d = CarDriver(FakeGate())
    d.start(right_30, 0.0)

    t, sent = spin(d, lambda wz: wz)

    assert t.finished is Finish.REACHED
    assert all(wz < 0 for wz in sent)
    assert math.degrees(d.turned_rad) == pytest.approx(-30.0, abs=2.5)


def test_without_gyro_turn_uses_the_sent_speed():
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)

    t, _ = spin(d, lambda wz: None)

    assert t.finished is Finish.REACHED
    assert math.degrees(d.turned_rad) == pytest.approx(90.0, abs=2.5)


def test_stalled_wheels_end_the_turn_by_time():
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)

    t, sent = spin(d, lambda wz: 0.0)

    assert t.finished is Finish.TIME_UP
    assert len(sent) * 0.1 == pytest.approx(LEFT_90.duration_s * 2 + 1.0, abs=0.15)


def test_stop_beats_a_gyro_turn():
    d = CarDriver(FakeGate())
    d.start(LEFT_90, 0.0)
    d.tick(None, 0.1, yaw_rate=0.0)
    d.start(STOP, 0.2)

    assert d.tick(None, 0.3, yaw_rate=1.0).is_stop


# ── 조이스틱 조종: 이어 받기 (#205) ──

DRIVE = Motion(MotionKind.FORWARD, 0.2, 0.0, 0.5, "🎮 조종 중", continuous=True)
DRIVE_BACK = Motion(MotionKind.BACKWARD, -0.1, 0.0, 0.5, "🎮 조종 중", continuous=True)


def test_drive_renew_keeps_obstacle_memory_and_extends_time():
    gate = FakeGate()
    d = CarDriver(gate)
    d.renew(DRIVE, 0.0)  # 처음: start와 같다
    assert gate.resets == 1
    for i in range(1, 20):  # 0.1초마다 이어 받는다 → 2초 동안 안 끝난다
        d.renew(DRIVE, i * 0.1)
        assert d.tick(None, i * 0.1 + 0.05).finished is None
    assert gate.resets == 1  # 이어 받는 동안 장애물 기억을 지우지 않는다


def test_drive_stops_by_itself_when_messages_stop():
    d = CarDriver(FakeGate())
    d.renew(DRIVE, 0.0)
    t = d.tick(None, 0.6)  # 0.5초 넘게 다음 drive가 없다
    assert t.finished is Finish.TIME_UP and t.is_stop


def test_drive_reports_blocked_at_once_and_keeps_going():
    """조이스틱이 막히면 첫 tick부터 blocked로 알린다 (1초 더 밀지 않아도, 2026-12-09 실물).
    끝내지는 않는다: 사각지대 기억을 지키고, 미는 동안 계속 앞으로 안 간다."""
    gate = FakeGate(ratio=0.0, reason="obstacle")
    d = CarDriver(gate, hold_s=1.0)
    d.renew(DRIVE, 0.0)
    first = d.tick(None, 0.05)
    assert first.blocked and first.linear_x == 0.0 and first.finished is None
    for i in range(1, 30):  # 3초 동안 계속 밀어도
        now = i * 0.1
        d.renew(DRIVE, now)
        t = d.tick(None, now + 0.05)
        assert t.blocked and t.linear_x == 0.0 and t.finished is None
    assert gate.resets == 1  # 장애물 기억을 지우지 않는다
    assert d.tick(None, 3.5).finished is Finish.TIME_UP  # 손을 떼면(drive가 안 오면) 끝


def test_drive_turn_still_works_while_blocked():
    """앞+돌기를 같이 밀면 앞은 막혀도 돌기는 그대로 (막힌 곳에서 몸을 돌려 나올 수 있게)."""
    d = CarDriver(FakeGate(ratio=0.0, reason="blind_spot"))
    d.renew(Motion(MotionKind.FORWARD, 0.2, 0.5, 0.5, "x", continuous=True), 0.0)
    t = d.tick(None, 0.1)
    assert t.blocked and t.linear_x == 0.0 and t.angular_z == pytest.approx(0.5)


def test_slow_or_no_data_is_not_blocked():
    """감속·카메라 값 없음은 장애물 알림이 아니다."""
    for ratio, reason in ((0.5, "slow"), (0.0, "no_data")):
        d = CarDriver(FakeGate(ratio=ratio, reason=reason))
        d.renew(DRIVE, 0.0)
        assert not d.tick(None, 0.1).blocked


def test_button_forward_still_waits_hold_time_before_blocked_finish():
    """버튼 앞으로(continuous 아님)는 예전처럼 1초 막혀 있어야 끝남(BLOCKED)."""
    d = CarDriver(FakeGate(ratio=0.0, reason="obstacle"), hold_s=1.0)
    d.start(FORWARD, 0.0)
    assert d.tick(None, 0.1).finished is None
    assert d.tick(None, 1.2).finished is Finish.BLOCKED


def test_drive_back_after_block_is_allowed():
    d = CarDriver(FakeGate(ratio=0.0, reason="obstacle"))
    d.renew(DRIVE, 0.0)
    d.renew(DRIVE_BACK, 0.1)  # 뒤로는 장애물 판단을 하지 않는다
    assert d.tick(None, 0.15).linear_x == pytest.approx(-0.1)


def test_renew_after_normal_command_starts_fresh():
    gate = FakeGate()
    d = CarDriver(gate)
    d.start(FORWARD, 0.0)
    d.renew(DRIVE, 0.1)  # 버튼 명령 중에 조이스틱 → 새로 시작
    assert d.active is DRIVE
    assert gate.resets == 2


def test_side_speed_is_slowed_with_obstacle_ratio():
    d = CarDriver(FakeGate(ratio=0.5, reason="slow"))
    d.start(Motion(MotionKind.FORWARD, 0.2, 0.0, 0.5, "x", linear_y=0.1, continuous=True), 0.0)
    t = d.tick(None, 0.1)
    assert t.linear_x == pytest.approx(0.1)
    assert t.linear_y == pytest.approx(0.05)


MOVE_60 = Motion(MotionKind.FORWARD, 0.2, 0.0, 3.0, "앞으로 60cm", distance_m=0.6)


def run_move(driver, until=20.0, step=0.1, center=None):
    sent = []
    t = 0.0
    while t < until:
        t = round(t + step, 6)
        tick = driver.tick(None if center is None else reading(center, t), t)
        if tick.finished is not None:
            return tick, sent, t
        sent.append(tick.linear_x)
    return None, sent, t


def test_move_with_distance_keeps_going_when_slowed():
    """2026-12-16: 30%로 느려지면 63cm 명령에 12cm만 가고 서서 멈췄다 갔다 했다."""
    d = CarDriver(FakeGate(ratio=0.3, reason="slow"))
    d.start(MOVE_60, 0.0)

    tick, sent, t = run_move(d, center=0.6)

    assert tick.finished is Finish.REACHED
    assert sum(v * 0.1 for v in sent) == pytest.approx(0.6, abs=0.02)
    assert t > MOVE_60.duration_s  # 시간이 지나도 서지 않았다
    assert min(sent) > 0  # 가는 동안 한 번도 서지 않았다
    assert d.closest_m == pytest.approx(0.6)


def test_move_with_distance_ends_at_full_speed_on_time():
    d = CarDriver(FakeGate())
    d.start(MOVE_60, 0.0)

    tick, sent, t = run_move(d)

    assert tick.finished is Finish.REACHED
    assert t == pytest.approx(3.0, abs=0.15)
    assert d.closest_m is None  # 앞 거리를 못 받았으면 남기지 않는다


def test_move_with_distance_still_ends_when_blocked():
    d = CarDriver(FakeGate(ratio=0.0, reason="obstacle"), hold_s=1.0)
    d.start(MOVE_60, 0.0)

    tick, _, _ = run_move(d, center=0.35)

    assert tick.finished is Finish.BLOCKED


def test_move_with_distance_has_a_time_cap():
    d = CarDriver(FakeGate(ratio=0.01, reason="slow"))  # 거의 안 감
    d.start(MOVE_60, 0.0)

    tick, _, t = run_move(d, until=60.0)

    assert tick.finished is Finish.TIME_UP
    assert t == pytest.approx(3.0 * 3.5 + 1.0, abs=0.15)
