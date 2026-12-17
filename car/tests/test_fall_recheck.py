"""fall_recheck 테스트 (#46). 차·카메라 대신 가짜 일(ports)을 쓴다."""

import pytest

from car.fall_recheck import (
    Look,
    Outcome,
    RecheckConfig,
    RecheckPorts,
    Room,
    Seen,
    choose_side,
    run_fall_recheck,
    side_clearance,
    turn_back_deg,
)

CFG = RecheckConfig()
OPEN = Room(front_m=1.0, left_m=None, right_m=None, unknown_ratio=0.05)


class Fake:
    """한 일을 순서대로 적어 둔다. looks는 보기마다 돌려줄 결과."""

    def __init__(self, looks, room=OPEN, rooms=None, ahead=1.0):
        self.looks = list(looks)
        self.rooms = list(rooms) if rooms is not None else None
        self.room_value = room
        self.ahead = ahead
        self.calls = []
        self.stopped = False

    def ports(self):
        return RecheckPorts(
            turn=lambda deg: self._do("turn", round(deg, 1)),
            drive_to=self._drive,
            look=self._look,
            room=self._room,
            back=lambda m: self._do("back", m),
            strafe=lambda m: self._do("strafe", m),
            cancelled=lambda: self.stopped,
            log=lambda msg: None,
        )

    def _do(self, name, value):
        self.calls.append((name, value))
        return True

    def _drive(self, arrive, max_m):
        self.calls.append(("drive", arrive))
        return self.ahead

    def _look(self, seconds, label):
        self.calls.append(("look", label))
        return self.looks.pop(0)

    def _room(self):
        return self.rooms.pop(0) if self.rooms is not None else self.room_value

    def names(self):
        return [name for name, _ in self.calls]


def test_confirmed_from_front_does_not_sidestep():
    fake = Fake([Look(Seen.CONFIRMED, moving=False)])

    result = run_fall_recheck(-35.0, fake.ports())

    assert result.outcome is Outcome.CONFIRMED
    assert result.moving is False
    assert fake.calls[:3] == [("turn", -35.0), ("drive", 1.0), ("look", "front")]
    assert "strafe" not in fake.names()


def test_small_bearing_does_not_turn():
    fake = Fake([Look(Seen.UPRIGHT)])
    result = run_fall_recheck(1.0, fake.ports())
    assert result.outcome is Outcome.NOT_FALLEN
    assert fake.names()[0] == "drive"


def test_unknown_from_front_then_confirmed_from_side():
    # 머리가 차 반대쪽: 정면은 모름, 옆걸음 뒤 옆에서 누움
    fake = Fake([Look(Seen.UNKNOWN), Look(Seen.CONFIRMED, moving=True)], ahead=1.0)

    result = run_fall_recheck(0.0, fake.ports())

    assert result.outcome is Outcome.CONFIRMED
    assert result.moving is True
    assert ("strafe", pytest.approx(0.5)) in fake.calls
    assert fake.calls[-1] == ("look", "side")
    # 양쪽이 비면 왼쪽으로 0.5m 비킨 뒤 오른쪽(-)으로 몸 가운데(1.0 + 0.8m 앞)를 향해 돈다
    assert ("turn", -15.5) in fake.calls


def test_nobody_up_close_is_a_false_alarm():
    fake = Fake([Look(Seen.NONE), Look(Seen.NONE)])
    assert run_fall_recheck(20.0, fake.ports()).outcome is Outcome.FALSE_ALARM


def test_person_seen_but_not_judged_stays_unchecked():
    fake = Fake([Look(Seen.UNKNOWN), Look(Seen.NONE)])
    assert run_fall_recheck(0.0, fake.ports()).outcome is Outcome.UNCHECKED
    fake = Fake([Look(Seen.NONE), Look(Seen.UNKNOWN)])
    assert run_fall_recheck(0.0, fake.ports()).outcome is Outcome.UNCHECKED


def test_no_room_to_sidestep():
    blocked = Room(front_m=1.0, left_m=0.5, right_m=0.6, unknown_ratio=0.05)
    fake = Fake([Look(Seen.UNKNOWN)], room=blocked)
    assert run_fall_recheck(0.0, fake.ports()).outcome is Outcome.UNCHECKED
    assert "strafe" not in fake.names()
    # 앞에서 한 장도 못 봤으면 착각
    fake = Fake([Look(Seen.NONE)], room=blocked)
    assert run_fall_recheck(0.0, fake.ports()).outcome is Outcome.FALSE_ALARM


def test_unmeasured_side_is_blocked_not_empty():
    # 2026-12-15 실물: 못 잰 쪽을 9m로 보고 옆걸음함
    murky = Room(front_m=1.0, left_m=None, right_m=None, unknown_ratio=0.6)
    assert side_clearance(None, 0.6, CFG) == 0.0
    assert choose_side(murky, CFG) is None
    assert side_clearance(None, 0.1, CFG) > CFG.side_min_clear_m
    assert choose_side(Room(1.0, 0.3, None, 0.1), CFG) == -1.0
    assert choose_side(Room(1.0, 1.5, 1.0, 0.6), CFG) == 1.0


def test_backs_off_when_front_is_too_close_before_sidestep():
    close = Room(front_m=0.26, left_m=None, right_m=None, unknown_ratio=0.05)
    fake = Fake([Look(Seen.UNKNOWN), Look(Seen.UPRIGHT)], rooms=[close, OPEN])

    result = run_fall_recheck(0.0, fake.ports())

    assert result.outcome is Outcome.NOT_FALLEN
    names = fake.names()
    assert names.index("back") < names.index("strafe")
    assert ("back", 0.15) in fake.calls


def test_stop_ends_with_unchecked():
    fake = Fake([Look(Seen.UNKNOWN)])
    fake.stopped = True
    assert run_fall_recheck(0.0, fake.ports()).outcome is Outcome.UNCHECKED
    assert "look" not in fake.names()


def test_turn_back_points_to_body_middle():
    # 왼쪽으로 0.5m, 몸 가운데는 1.8m 앞 → 오른쪽으로 약 16°
    assert turn_back_deg(1.0, 1.0, CFG) == pytest.approx(-15.5, abs=0.1)
    assert turn_back_deg(-1.0, None, CFG) == pytest.approx(15.5, abs=0.1)


def test_config_checks():
    with pytest.raises(ValueError):
        RecheckConfig(side_step_m=0)
    with pytest.raises(ValueError):
        RecheckConfig(max_unknown_ratio=1.5)
