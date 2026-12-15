"""owner_call 테스트: 이리 와 빛 찾기 → 돌기 → 다가가기 (가짜 팔·바퀴·카메라)."""

import math
from dataclasses import dataclass

import numpy as np
import pytest

from car.object_search import Action, ActionKind
from car.owner_call import (
    ARM_FAILED,
    AT_OWNER_MAX_S,
    CALL_REST_POSE,
    HOME_CALL_PANS_DEG,
    OWNER_LOST,
    WRIST_HFOV_DEG,
    OwnerCallPorts,
    OwnerSpot,
    arm_command,
    beacon_in_box,
    call_config,
    finish_message,
    look_again,
    look_beacon_sliding,
    look_scan,
    look_verify,
    near_beacon,
    pick_owner,
    pixel_angle,
    run_owner_call,
    still_at_owner,
)
from car.owner_find import OwnerFind, OwnerFindConfig, OwnerFindResult

WIDTH, HEIGHT = 640, 480
FRAME_DT = 0.1  # 손목 카메라 약 10장/초
FX = (WIDTH / 2) / math.tan(math.radians(WRIST_HFOV_DEG) / 2)


def x_of(angle_deg):
    """각도(왼쪽 +) → 화면 가로 위치."""
    return WIDTH / 2 - FX * math.tan(math.radians(angle_deg))


@dataclass
class FakeBeacon:
    found: bool
    angle_deg: float = 0.0
    x_px: float = 0.0
    y_px: float = 240.0
    hz: float = 2.0
    contrast: float = 120.0
    size_px: float = 30.0
    separation: float = 6.0
    reason: str = ""


class FakeCar:
    """팔·바퀴·손목 카메라 흉내. 빛(beacon_deg)과 사람(person_deg)은 처음 차 방향 기준 각도."""

    def __init__(self, beacon_deg=None, person_deg="same", arm_ok=True, approach_ok=True):
        self.t = 0.0
        self.heading = 0.0
        self.pan = 0.0
        self.beacon_deg = beacon_deg
        self.person_deg = beacon_deg if person_deg == "same" else person_deg
        self.arm_ok = arm_ok
        self.approach_ok = approach_ok
        self.calls = []
        self.cancel_when = None  # (calls 수) 이만큼 일하면 멈춤이 들어온다
        self.beacon_looks = None  # 빛이 잡히는 find 횟수 (None이면 늘). 잠깐 깜빡인 다른 빛 흉내
        # 사람 없는 곳의 가짜 깜빡임 (처음 차 방향 기준 각도). flicker_looks번 먼저 잡히거나,
        # 차가 flicker_from_heading°만큼 돈 뒤로는 워치 빛 대신 이것만 잡힌다 (2026-12-11 실물)
        self.flicker_deg = None
        self.flicker_looks = 0
        self.flicker_from_heading = None
        # 늘 깜빡이는 다른 빛 (보이는 곳에서는 워치 빛보다 먼저 잡힘)
        self.flicker_always = False
        # 빛을 실제로 잡을 수 있는 화면 반폭. 화면 가장자리에서는 빛 찾기가 잘 안 된다
        # (2026-12-11 실물)
        self.beacon_half_deg = WRIST_HFOV_DEG / 2
        self.person_width_px = None  # 주면 사람 상자를 이 폭으로, 화면 밖은 잘라서 (가까운 사람)
        self.stranger_deg = None  # 빛 없는 다른 사람 (처음 차 방향 기준 각도)

    # 손발
    def arm(self, cmd, timeout_s):
        self.calls.append(("arm", cmd))
        self.t += 1.0
        if cmd["cmd"] == "pan" and self.arm_ok:
            self.pan = cmd["pan_deg"]
        return self.arm_ok

    def turn(self, deg):
        self.calls.append(("turn", deg))
        self.t += 1.0
        self.heading += deg
        return True

    def approach(self):
        self.calls.append(("approach",))
        self.t += 5.0
        return self.approach_ok

    def _in_view(self, deg):
        if deg is None:
            return None
        rel = deg - (self.heading + self.pan)
        return rel if abs(rel) < WRIST_HFOV_DEG / 2 else None

    def collect(self, start, seconds):
        self.t = max(self.t, start)
        frames, times = [], []
        end = self.t + seconds
        while self.t < end - 1e-9:
            frames.append(np.zeros((HEIGHT, WIDTH, 3), np.uint8))
            times.append(self.t)
            self.t += FRAME_DT
        return frames, times

    def find(self, frames, times):
        if self.flicker_deg is not None and len(frames) >= 8:
            hidden = (
                self.flicker_from_heading is not None and self.heading >= self.flicker_from_heading
            )
            if self.flicker_looks > 0 or hidden or self.flicker_always:
                self.flicker_looks = max(0, self.flicker_looks - 1)
                rel = self._in_view(self.flicker_deg)
                if rel is not None:
                    return FakeBeacon(True, rel, x_of(rel), y_px=41.0, contrast=44.0, size_px=4.7)
                if hidden:
                    return FakeBeacon(False, reason="깜빡임 없음")
        rel = self._in_view(self.beacon_deg)
        if rel is not None and abs(rel) >= self.beacon_half_deg:
            rel = None
        if rel is None or len(frames) < 8 or self.beacon_looks == 0:
            return FakeBeacon(False, reason="깜빡임 없음")
        if self.beacon_looks is not None:
            self.beacon_looks -= 1
        return FakeBeacon(True, rel, x_of(rel))

    def people(self, bgr):
        return [b for b in (self._box(self.person_deg), self._box(self.stranger_deg)) if b]

    def _box(self, deg):
        if self.person_width_px is None or deg is None:
            rel = self._in_view(deg)
            if rel is None:
                return None
            x = x_of(rel)
            return (x - 40, 100, x + 40, 420)
        rel = deg - (self.heading + self.pan)
        if abs(rel) >= 80:
            return None
        x = x_of(rel)
        half = self.person_width_px / 2
        x0, x1 = max(0.0, x - half), min(WIDTH - 1.0, x + half)
        return (x0, 100, x1, 420) if x1 - x0 >= 10 else None

    def cancelled(self):
        return self.cancel_when is not None and len(self.calls) >= self.cancel_when

    def ports(self):
        return OwnerCallPorts(
            arm=self.arm,
            turn=self.turn,
            approach=self.approach,
            collect=self.collect,
            people=self.people,
            find=self.find,
            now=lambda: self.t,
            sleep=lambda s: setattr(self, "t", self.t + s),
            cancelled=self.cancelled,
        )


def run(car, docked=True, **kw):
    flow = OwnerFind(call_config(docked))
    flow.start(car.t)
    return run_owner_call(flow, car.ports(), **kw)


# ---------- 사람과 빛 ----------


def test_pick_owner_prefers_box_containing_beacon():
    near, far = (100, 0, 200, 300), (300, 0, 500, 400)
    assert pick_owner([far, near], 150) == near
    assert pick_owner([far, near], 250) == near  # 둘 다 밖이면 가까운 쪽
    assert pick_owner([], 100) is None


def test_near_beacon_widens_box_by_its_width():
    box = (100, 0, 200, 300)
    assert near_beacon(box, 0)
    assert near_beacon(box, 300)
    assert not near_beacon(box, 301)


def test_beacon_in_box_allows_margin_above_and_below():
    box = (100, 100, 200, 300)
    assert beacon_in_box(box, 150, 40)  # 높이 200의 30% = 60 위까지
    assert not beacon_in_box(box, 150, 39)
    assert not beacon_in_box(box, 301, 200)


def test_pixel_angle_left_is_positive():
    assert pixel_angle(WIDTH / 2, WIDTH) == pytest.approx(0.0)
    assert pixel_angle(0, WIDTH) == pytest.approx(WRIST_HFOV_DEG / 2)
    assert pixel_angle(x_of(-20.0), WIDTH) == pytest.approx(-20.0)


def test_arm_command_shapes():
    pose = arm_command(Action(ActionKind.ARM_POSE, "high_wide"))
    assert pose == {"cmd": "pose", "name": "high_wide"}
    assert arm_command(Action(ActionKind.ARM_PAN, 60.0)) == {"cmd": "pan", "pan_deg": 60.0}
    assert arm_command(Action(ActionKind.ARM_TILT, 15.0)) == {"cmd": "tilt", "deg": 15.0}
    with pytest.raises(ValueError):
        arm_command(Action(ActionKind.CAR_TURN, 10.0))


def test_call_config_does_not_fall_back_and_approaches_with_arm_up():
    cfg = call_config(docked=True)
    assert not cfg.fallback_to_person
    assert cfg.rest_pose == CALL_REST_POSE
    assert cfg.approach_arm_up
    assert cfg.car_turns == 0
    assert cfg.pans_deg == HOME_CALL_PANS_DEG
    away = call_config(docked=False)
    assert away.car_turns == OwnerFindConfig().car_turns
    assert away.pans_deg == HOME_CALL_PANS_DEG  # 집 밖도 30°마다 (2026-12-14)


def _result(reason):
    return OwnerFindResult(found=False, reason=reason, by_beacon=True, bearing_deg=None)


def test_look_again_once_when_owner_not_reached():
    assert look_again(_result("not_found"), 1)
    assert look_again(_result(OWNER_LOST), 1)
    assert not look_again(_result("not_found"), 2)  # 두 번째 둘러보기 뒤에는 그만
    assert not look_again(None, 1)  # 멈춤
    assert not look_again(_result(ARM_FAILED), 1)  # 팔이 고장이면 다시 해도 안 됨
    assert not look_again(_result("cannot_reach"), 1)  # 다가가다 막힘은 다가가기가 답함


# ---------- 보는 눈 ----------


def test_sliding_window_finds_beacon():
    car = FakeCar(beacon_deg=10.0)
    res, frames, n = look_beacon_sliding(car.ports(), 0.0, 1.2, 3.6)
    assert res.found
    assert res.angle_deg == pytest.approx(10.0)
    assert n >= 8


def test_sliding_window_without_beacon_collects_all_time():
    car = FakeCar()
    res, _, n = look_beacon_sliding(car.ports(), 0.0, 1.2, 3.6)
    assert res is not None and not res.found
    assert n >= 30  # 3.6초 다 모았다


def test_look_scan_beacon_on_person():
    car = FakeCar(beacon_deg=-12.0)
    look = look_scan(car.ports(), 0.0, 1.2)
    assert look.found
    assert look.angle_deg == pytest.approx(-12.0)
    assert "사람 근처" in look.info
    assert "크기 30.0px" in look.info and "사람 (" in look.info  # 착각을 되짚을 숫자


def test_look_scan_beacon_without_person_still_found_for_recheck():
    car = FakeCar(beacon_deg=-12.0, person_deg=None)
    look = look_scan(car.ports(), 0.0, 1.2)
    assert look.found
    assert "돌아서 확인" in look.info


def test_look_scan_nothing():
    assert not look_scan(FakeCar().ports(), 0.0, 1.2).found


def test_look_verify_aims_at_person_holding_beacon():
    car = FakeCar(beacon_deg=8.0, person_deg=6.0)
    look = look_verify(car.ports(), 0.0, 1.2)
    assert look.found
    assert look.angle_deg == pytest.approx(6.0, abs=0.01)


def test_look_verify_without_beacon_is_not_found_even_with_person():
    """빛을 다시 못 보면 앞에 사람이 있어도 주인으로 보지 않는다 (2026-12-10 실물 착각)."""
    car = FakeCar(beacon_deg=None, person_deg=3.0)
    assert not look_verify(car.ports(), 0.0, 1.2).found


def test_look_verify_beacon_without_person_is_not_found():
    """다가가기는 빛 가진 사람만 따라가니, 사람 없는 빛 방향을 믿어도 갈 수 없다."""
    car = FakeCar(beacon_deg=-7.0, person_deg=None)
    look = look_verify(car.ports(), 0.0, 1.2)
    assert not look.found
    assert "무시" in look.info


def test_look_verify_uses_beacon_when_person_is_cut_at_screen_edge():
    """가까운 사람이 화면 끝에서 잘리면 상자 가운데는 실제보다 화면 안쪽이다: 빛 위치로 잰다."""
    car = FakeCar(beacon_deg=-30.0, person_deg=-34.0)
    car.person_width_px = 260
    look = look_verify(car.ports(), 0.0, 1.2)
    assert look.found and look.on_person
    assert look.angle_deg == pytest.approx(-30.0, abs=0.5)


def test_look_verify_nothing():
    assert not look_verify(FakeCar().ports(), 0.0, 1.2).found


def test_look_verify_keeps_looking_past_a_flicker_without_person():
    """사람 없는 깜빡임을 먼저 잡아도 남은 시간 동안 사람 근처 빛을 더 찾는다 (2026-12-11 실물)."""
    car = FakeCar(beacon_deg=2.0, person_deg=0.0)
    car.flicker_deg, car.flicker_looks = 25.0, 1
    look = look_verify(car.ports(), 0.0, 1.2)
    assert look.found and look.on_person
    assert look.angle_deg == pytest.approx(0.0, abs=0.01)


def test_look_verify_ignores_flicker_without_person():
    """사람 없는 빛만 보이면 안 보인 것으로 친다."""
    car = FakeCar(beacon_deg=None, person_deg=0.0)
    car.flicker_deg, car.flicker_from_heading = 25.0, 0.0
    look = look_verify(car.ports(), 0.0, 1.2)
    assert not look.found
    assert "무시" in look.info


# ---------- 실행 ----------


def test_flicker_without_person_is_a_mistake_and_scan_goes_on():
    """2026-12-11 실물: 집에서 왼쪽 60°에 사람 없는 작은 깜빡임을 먼저 잡아 91° 돌았고, 다시 볼 때도
    사람 없이 그 빛만 보여 그쪽으로 다가가다 놓쳤다. 오른쪽 대각선 2m의 주인은 둘러보지도 못했다.
    이제 다시 보기에서 빛 가진 사람을 못 보면 착각으로 보고 남은 곳을 둘러본다."""
    car = FakeCar(beacon_deg=-45.0)
    car.flicker_deg, car.flicker_always = 88.0, True
    result = run(car, docked=True)
    assert result is not None and result.found and result.reason == "beacon"
    assert car.heading == pytest.approx(-45.0, abs=5.0)
    assert ("approach",) in car.calls


def test_flicker_after_owner_confirmed_does_not_turn_away():
    """2026-12-11 실물: 빛 가진 사람을 11/11장 확인하고 가운데로 맞추려 10° 돈 뒤, 다시 보기에서
    화면 왼쪽 위 사람 없는 깜빡임을 잡아 26° 더 돌아 주인을 놓쳤다. 이제는 무시하고 다가간다.
    (워치 빛은 그대로 켜져 있었다: 가짜 깜빡임이 먼저 한 번 잡히고 그 뒤 워치 빛이 잡힌다)"""
    car = FakeCar(beacon_deg=40.0, person_deg=48.0)
    looks = car.find
    shown = []

    def find(frames, times):
        if car.heading >= 45.0 and not shown and len(frames) >= 8:
            shown.append(True)  # 두 번째 돈 뒤 처음 보는 창에서는 가짜 깜빡임이 먼저 잡힌다
            rel = 75.0 - (car.heading + car.pan)
            return FakeBeacon(True, rel, x_of(rel), y_px=41.0, contrast=44.0, size_px=4.7)
        return looks(frames, times)

    car.find = find
    result = run(car)
    assert shown
    turns = [c[1] for c in car.calls if c[0] == "turn"]
    assert turns == [pytest.approx(40.0, abs=0.5), pytest.approx(8.0, abs=0.5)]
    assert ("approach",) in car.calls
    assert result is not None and result.found


def test_at_home_owner_between_views_is_found():
    """2026-12-11 실물: 집에서 오른쪽 약 30°에 있으면 정면·60° 두 화면 가장자리에 걸려 못 찾았다.
    이제 30°마다 봐서 어디에 있어도 한 화면의 가운데 근처에 들어온다."""
    car = FakeCar(beacon_deg=-30.0)
    car.beacon_half_deg = 25.0
    result = run(car, docked=True)
    assert result.found and result.reason == "beacon"
    assert car.heading == pytest.approx(-30.0, abs=5.0)


def test_at_home_looks_at_five_spots_in_front():
    car = FakeCar(beacon_deg=None)
    run(car, docked=True)
    pans = [c[1]["pan_deg"] for c in car.calls if c[0] == "arm" and c[1]["cmd"] == "pan"]
    assert pans == [0.0, 30.0, 60.0, -30.0, -60.0]


def test_light_lost_after_owner_confirmed_looks_once_more_then_goes_to_nobody():
    """2026-12-11 실물: 빛 가진 사람을 확인하고 더 돈 뒤 빛을 못 보자 지금 방향을 믿고 출발해,
    정면의 빛 없는 다른 사람에게 갔다. 이제 그 자리에서 한 번 더 보고, 없으면 아무에게도 안 간다."""
    car = FakeCar(beacon_deg=40.0, person_deg=48.0)
    car.stranger_deg = 46.0
    car.beacon_looks = 2  # 처음 찾을 때와 첫 다시 보기에서만 빛이 잡힌다
    result = run(car)
    assert ("approach",) not in car.calls
    assert result == OwnerFindResult(False, OWNER_LOST, True, None)
    assert car.calls[-1] == ("arm", {"cmd": "pose", "name": CALL_REST_POSE})
    assert finish_message(result)[1].startswith("주인을 놓쳤어요")


def test_light_back_on_second_look_still_approaches():
    car = FakeCar(beacon_deg=40.0, person_deg=48.0)
    car.beacon_looks = 2
    looks = car.find

    def find(frames, times):
        if car.beacon_looks == 0:
            car.beacon_looks = None  # 다시 볼 때 잠깐 놓쳤다가, 한 번 더 볼 때 다시 잡힘
            return FakeBeacon(False, reason="깜빡임 없음")
        return looks(frames, times)

    car.find = find
    result = run(car)
    assert ("approach",) in car.calls
    assert result is not None and result.found


def test_owner_on_the_left_turns_then_approaches():
    car = FakeCar(beacon_deg=55.0)  # 받침 +60°에서 보인다
    result = run(car)

    assert result.found and result.reason == "beacon"
    assert car.heading == pytest.approx(55.0, abs=5.0)
    kinds = [c[0] for c in car.calls]
    assert kinds.index("turn") < kinds.index("approach")
    # 다가가기 전에는 팔을 내리지 않고(손목 카메라로 보며 감), 끝나면 접어 둔다
    before = car.calls[: kinds.index("approach")]
    assert not [c for c in before if c[0] == "arm" and c[1].get("name") == CALL_REST_POSE]
    assert car.calls[-1] == ("arm", {"cmd": "pose", "name": CALL_REST_POSE})
    assert car.calls[0] == ("arm", {"cmd": "pose", "name": "high_wide"})


def test_owner_in_front_looks_again_without_turning():
    car = FakeCar(beacon_deg=2.0)
    result = run(car)
    assert result.reason == "beacon"
    assert not [c for c in car.calls if c[0] == "turn"]
    assert ("approach",) in car.calls


def test_no_beacon_goes_to_nobody_and_folds():
    car = FakeCar(beacon_deg=None, person_deg=0.0)  # 앞에 사람은 있지만 빛이 없다
    result = run(car)

    assert result == OwnerFindResult(False, "not_found")
    assert ("approach",) not in car.calls
    assert car.calls[-1] == ("arm", {"cmd": "pose", "name": CALL_REST_POSE})
    assert finish_message(result)[1].startswith("빛을 못 찾았어요")


def test_flicker_seen_once_is_not_the_owner():
    """정면에서 다른 깜빡임을 한 번 보고, 다시 볼 때 빛이 없으면 사람이 있어도 가지 않는다."""
    car = FakeCar(beacon_deg=4.0, person_deg=4.0)
    car.beacon_looks = 1
    result = run(car)

    assert result == OwnerFindResult(False, "not_found")
    assert ("approach",) not in car.calls
    # 착각으로 보고 남은 곳(+60°·-60°)을 계속 둘러봤다
    pans = [c[1]["pan_deg"] for c in car.calls if c[0] == "arm" and c[1]["cmd"] == "pan"]
    assert 60.0 in pans and -60.0 in pans


def test_arm_not_answering_stops_without_moving():
    car = FakeCar(beacon_deg=0.0, arm_ok=False)
    result = run(car)

    assert result.reason == ARM_FAILED
    assert car.calls == [("arm", {"cmd": "pose", "name": "high_wide"})]  # 다시 시도하지 않는다
    assert finish_message(result) == ("idle", "팔이 응답하지 않아 주인을 찾지 못했어요")


def test_stop_cancels_right_away():
    car = FakeCar(beacon_deg=55.0)
    car.cancel_when = 3
    assert run(car) is None
    assert len(car.calls) == 3
    assert ("approach",) not in car.calls


def test_approach_failure_is_cannot_reach():
    car = FakeCar(beacon_deg=0.0, approach_ok=False)
    result = run(car)
    assert not result.found and result.reason == "cannot_reach"
    assert finish_message(result)[0] == "stopped"


def test_away_from_home_looks_all_around():
    car = FakeCar(beacon_deg=180.0)  # 뒤쪽: 집이 아니면 차를 돌려 찾는다
    result = run(car, docked=False)
    assert result.reason == "beacon"
    assert car.heading % 360 == pytest.approx(180.0, abs=5.0)


def test_at_home_does_not_look_behind():
    car = FakeCar(beacon_deg=180.0)
    result = run(car, docked=True)
    assert result.reason == "not_found"
    assert not [c for c in car.calls if c[0] == "turn"]


def test_finish_message_for_stop_and_arrival():
    assert finish_message(None) == ("idle", "멈췄어요")
    assert finish_message(OwnerFindResult(True, "beacon", True))[0] == "arrived"
    assert finish_message(OwnerFindResult(False, "time_limit"))[0] == "idle"


# ---------- 한 번 더 둘러보기·물어와 (2026-12-14 사용자 결정) ----------


def test_retry_left_keeps_the_arm_up_when_light_not_found():
    """한 번 더 둘러볼 거면 팔을 접었다 펴지 않는다."""
    car = FakeCar(beacon_deg=None, person_deg=0.0)
    result = run(car, retry_left=True)

    assert result == OwnerFindResult(False, "not_found")
    assert car.calls[-1] != ("arm", {"cmd": "pose", "name": CALL_REST_POSE})
    assert look_again(result, 1)


def test_retry_left_keeps_the_arm_up_when_owner_lost():
    car = FakeCar(beacon_deg=40.0, person_deg=48.0)
    car.stranger_deg = 46.0
    car.beacon_looks = 2
    result = run(car, retry_left=True)

    assert result.reason == OWNER_LOST
    assert ("arm", {"cmd": "pose", "name": CALL_REST_POSE}) not in car.calls


def test_keep_arm_skips_folding_after_reaching_the_owner():
    """물어와 도중 이리 와: 주인 앞에서 팔을 든 채 등지고 돈다."""
    car = FakeCar(beacon_deg=55.0)
    result = run(car, keep_arm=True)

    assert result.found and result.reason == "beacon"
    assert ("approach",) in car.calls
    assert ("arm", {"cmd": "pose", "name": CALL_REST_POSE}) not in car.calls


def test_keep_arm_still_folds_when_the_light_is_not_found():
    car = FakeCar(beacon_deg=None, person_deg=0.0)
    run(car, keep_arm=True)

    assert car.calls[-1] == ("arm", {"cmd": "pose", "name": CALL_REST_POSE})


# ---------- 주인 앞 기억 ----------

SPOT = OwnerSpot(1.0, 2.0, 0.0, 100.0)


def test_still_at_owner_when_the_car_barely_moved():
    assert still_at_owner(SPOT, 1.05, 2.05, math.radians(10.0), 160.0)


def test_not_at_owner_after_moving_turning_or_waiting_too_long():
    assert not still_at_owner(None, 1.0, 2.0, 0.0, 100.0)
    assert not still_at_owner(SPOT, 1.2, 2.0, 0.0, 101.0)  # 20cm
    assert not still_at_owner(SPOT, 1.0, 2.0, math.radians(30.0), 101.0)
    assert not still_at_owner(SPOT, 1.0, 2.0, 0.0, 100.0 + AT_OWNER_MAX_S + 1.0)


def test_turn_check_wraps_around():
    spot = OwnerSpot(0.0, 0.0, math.radians(179.0), 0.0)
    assert still_at_owner(spot, 0.0, 0.0, math.radians(-179.0), 1.0)
