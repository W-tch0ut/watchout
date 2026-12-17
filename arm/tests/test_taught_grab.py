"""taught_grab: 가짜 팔 · 가짜 카메라로 '기준 기록 → 한 번 재기 → 옮긴 가르친 자세로 집기' 확인."""

import time

import numpy as np
import pytest

import taught_grab as tg

J_TRUE = np.array([[-900.0, 150.0], [100.0, -1100.0]])  # 팔 1m 이동 → 물건 픽셀 이동 (가짜 카메라)
REAL_FIXED_CLEAR = tg.fixed_clear_cm  # 가짜로 바꾸기 전 진짜
REAL_MEASURE_GOALS = tg.measure_goals  # 가짜로 바꾸기 전 진짜 (마지막 시험이 씀)
REF_PX = np.array([320.0, 260.0])  # 물건이 테이프 위 · 팔이 재는 자리일 때 픽셀
J_FINE = J_TRUE * 2.0  # 가까이(B안) 보면 2배 크게
REF_FINE = np.array([260.0, 230.0])  # 가까이 보는 자리에서 물건 픽셀


class FakeSkills:
    def __init__(self):
        self.arm = np.zeros(2)  # 팔이 재는 자리에서 옮긴 양 (m) — 실제로 간 곳
        self.fine = False  # 가까이 보는 자세인가
        self.scale = 1.0  # 진짜 팔 흉내: 명령보다 덜 감 (0.8 = 80% 만)
        self.bias = np.zeros(2)  # 진짜 팔 흉내: 늘 같은 쪽으로 어긋남 (m)
        self.moves = []
        self.picked = None
        self.fail_reason = ""

    # 재는 자세는 가짜 measure_goals 가 {"d": (앞 m, 왼 m)} 로 줌
    def move_safely(self, goals, label, speed=None, avoid_car=False):
        self._go(goals, label)

    def _move_sync(self, goals, label, speed, allow_block=False):
        self._go(goals, label)

    def _go(self, goals, label):
        self.arm = self.scale * np.array(goals["d"], float) + self.bias
        self.fine = bool(goals.get("fine"))
        self.moves.append(label)

    def pick_taught(self, above, down):
        self.picked = (above, down)
        return True


class FakeWorld:
    """물건이 테이프에서 obj_m (앞, 왼 m) 만큼 떨어져 있음"""

    def __init__(self, skills, obj_m=(0.0, 0.0), seen=True, cut=False):
        self.skills, self.obj_m, self.seen, self.cut = skills, np.array(obj_m), seen, cut
        self.twin = False
        self.angle = 0.0  # 물건이 돌아간 각도 (°, 사진 기준)

    def px(self):
        if self.skills.fine:
            return REF_FINE + J_FINE @ (self.skills.arm - self.obj_m)
        return REF_PX + J_TRUE @ (self.skills.arm - self.obj_m)


def _texture():
    import cv2

    rng = np.random.default_rng(7)
    t = rng.integers(0, 255, (150, 220), dtype=np.uint8)
    t = cv2.GaussianBlur(t, (0, 0), 2.0)  # 리모컨 버튼 같은 무늬 (흐리게 → 소수점 위치)
    for dy in (-55, 55):  # 흰 테이프 두 개 (손가락이 닿는 앞뒤 가장자리) — 가운데 = 집는 점
        cv2.circle(t, (110, 75 + dy), 13, 250, -1)
    return t


TEXTURE = _texture()


class FakeCam:
    """world 의 물건 픽셀 자리에 무늬를 그린 사진 (소수점 자리도 그대로)"""

    def __init__(self, world=None):
        self.n, self.world = 0, world

    def latest(self):
        import cv2

        self.n += 1
        img = np.full((480, 640), 128, np.uint8)
        w = self.world
        if w is not None and w.seen:
            u, v = w.px()
            th, tw = TEXTURE.shape
            M = cv2.getRotationMatrix2D(
                (tw / 2, th / 2), w.angle, 1.0
            )  # 집는 점(가운데)을 중심으로 돌림
            M[0, 2] += u - tw / 2
            M[1, 2] += v - th / 2
            img = cv2.warpAffine(
                TEXTURE, M, (640, 480), borderMode=cv2.BORDER_CONSTANT, borderValue=128
            )
            if w.twin:  # 똑같은 무늬가 하나 더 (헷갈림 시험)
                M[0, 2] -= 200  # 화면 안에 다 들어가게
                img2 = cv2.warpAffine(
                    TEXTURE, M, (640, 480), borderMode=cv2.BORDER_CONSTANT, borderValue=128
                )
                img = np.where(img2 != 128, img2, img)
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), time.time() + self.n * 1e-3  # 매번 새 사진

    def stop(self):
        pass


class FakeFinder:
    def __init__(self, world):
        self.world = world

    def session(self):
        import contextlib

        return contextlib.nullcontext()

    def detect(self, frame):
        if not self.world.seen:
            return []
        u, v = self.world.px()
        x1 = 0 if self.world.cut else u - 40
        return [{"name": "remote", "box": [x1, v - 20, u + 40, v + 20], "conf": 0.9}]

    def close(self):
        pass


# 시험용 설정과 쥐는 자세. 진짜 값은 팔·집게마다 달라 저장소에 없다 (arm/README.md) → 실제 집기에 쓰지 말 것
TEST_PRESET = {
    "above_m": 0.165,
    "descend_open": 100,
    "grip_torque": 160,
    "grasp_max": 35,
    "regrasp_dx_cm": 0,
    "taught_lower_cm": 0.5,
    "descend_speed": 80,
    "fixed_clear_cm": 0,
}
TEST_PRESETS = {
    "remote": TEST_PRESET,
    "teddy": {
        **TEST_PRESET,
        "taught_lower_cm": 0,
        "locate": "yolo",
        "measure_up": 0.22,
        "fixed_clear_cm": 1.0,
    },
}
TEST_DOWN = {
    "remote": {1: 1992, 2: 2563, 3: 2214, 4: 2386, 5: 2149},
    "teddy": {1: 2058, 2: 2592, 3: 2336, 4: 2185, 5: 2037},
}


@pytest.fixture(autouse=True)
def taught_data(monkeypatch, tmp_path_factory):
    """모든 시험이 시험용 설정·자세만 보게 한다 (이 PC 의 진짜 data/ 와 상관없이 같은 결과)"""
    import json

    import taught_poses

    root = tmp_path_factory.mktemp("taught")
    for name, preset in TEST_PRESETS.items():
        (root / f"{name}.json").write_text(json.dumps(preset), encoding="utf-8")
    monkeypatch.setattr(tg, "PRESET_DIR", root)
    monkeypatch.setattr(taught_poses, "DIR", root / "grab_poses")
    monkeypatch.setattr(taught_poses, "GRIPPER_FILE", root / "grab_poses" / "지금_집게.txt")
    for name, down in TEST_DOWN.items():
        taught_poses.save(name, tg.SPOT, "down", down)


@pytest.fixture(autouse=True)
def fake_measure_goals(monkeypatch, tmp_path):
    monkeypatch.setattr(
        tg, "measure_goals", lambda obj, dx=0.0, dy=0.0, extra_up=0.0: {"d": (dx, dy)}
    )
    monkeypatch.setattr(
        tg,
        "fine_goals",
        lambda obj, fwd, left, fine, extra_up=0.0: {"d": (fwd, left), "fine": True},
    )
    monkeypatch.setattr(
        tg.config, "DATA_DIR", tmp_path
    )  # 실제 grab_mode.txt와 진단 사진을 건드리지 않음
    monkeypatch.setattr(
        tg, "fixed_clear_cm", lambda preset: 0.0
    )  # 진짜 물건 설정의 고정 손가락 여유 안 읽게
    monkeypatch.setattr(
        tg, "BAND_HSV", (0, 180, 0, 0)
    )  # 가짜 카메라는 회색 → 노란 띠 검사는 아래 따로 시험


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(tg, "REF_DIR", tmp_path)
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    import vision.grip_align as ga

    monkeypatch.setattr(ga, "FRAME_GAP", 0)
    skills = FakeSkills()
    world = FakeWorld(skills)

    def eyes():
        return tg.WristEyes(
            log=lambda *a: None,
            make_camera=lambda: FakeCam(world),
            make_finder=lambda: FakeFinder(world),
        )

    with eyes() as e:
        tg.record_ref(skills, e, "remote", log=lambda *a: None)
    return skills, world, eyes


def test_record_ref_learns_camera_table(setup):
    import json

    data = json.loads(tg.ref_file("remote").read_text(encoding="utf-8"))
    assert np.allclose(data["J"], J_TRUE, atol=1)
    assert np.allclose(data["ref_px"], REF_PX, atol=0.5)


@pytest.mark.parametrize("travel", [0.0, 0.6])
def test_default_template_measure_warms_camera_during_move(setup, monkeypatch, travel):
    from vision import camera, object_finder

    skills, world, _ = setup
    events = []
    now = [10.0]
    monkeypatch.setattr(tg.time, "monotonic", lambda: now[0])

    def sleep(seconds):
        events.append(("sleep", seconds))
        now[0] += seconds

    class CameraWithoutDetector(FakeCam):
        def __init__(self, *_):
            super().__init__(world)

        def start(self):
            events.append(("start", now[0]))
            self.started_at = time.time()

        def latest(self):
            events.append(("frame", now[0]))
            frame, stamp = super().latest()
            if self.n == 1:
                return frame, self.started_at  # 재는 자세로 가기 전에 카메라가 받은 사진
            return frame, stamp

        def stop(self):
            events.append(("stop", now[0]))

    def unexpected_detector():
        pytest.fail("무늬 찾기는 물체 인식 칩을 열지 않아야 함")

    def move(*args, **kwargs):
        events.append(("move", now[0]))
        now[0] += travel
        return True

    monkeypatch.setattr(camera, "Camera", CameraWithoutDetector)
    monkeypatch.setattr(object_finder, "ObjectFinder", unexpected_detector)
    monkeypatch.setattr(tg.time, "sleep", sleep)
    monkeypatch.setattr(tg, "_go_measure_settled", move)
    ok, _, _ = tg.measure_only(skills, "remote", log=lambda _: None)
    assert ok
    assert events[:2] == [("start", 10.0), ("move", 10.0)]
    frame_event = ("frame", 10.0 + max(0.5, travel))
    if travel < 0.5:
        assert events[2:4] == [("sleep", 0.5 - travel), frame_event]
    else:
        assert events[2] == frame_event
    assert sum(kind == "frame" for kind, _ in events) == tg.TPL_FRAMES + 1
    assert events[-1][0] == "stop"


def test_yolo_chip_error_closes_camera_before_arm_moves(teddy, monkeypatch):
    from vision import camera, object_finder

    skills, world, _, _ = teddy
    skills.moves.clear()
    cam = FakeCam(world)
    cam.start = lambda: None
    closed = []
    cam.stop = lambda: closed.append("camera")

    class BusyFinder(FakeFinder):
        def session(self):
            return self

        def __enter__(self):
            raise object_finder.ChipBusy("busy")

        def __exit__(self, *_):
            pytest.fail("열지 못한 칩 세션을 종료하면 안 됨")

        def close(self):
            closed.append("finder")

    monkeypatch.setattr(camera, "Camera", lambda *_: cam)
    monkeypatch.setattr(object_finder, "ObjectFinder", lambda: BusyFinder(world))
    with pytest.raises(object_finder.ChipBusy):
        tg.measure_only(skills, "teddy", log=lambda _: None)
    assert skills.moves == []
    assert closed == ["finder", "camera"]


@pytest.mark.parametrize("obj_m", [(0.02, 0.0), (-0.025, 0.0), (0.0, 0.015), (0.01, -0.02)])
def test_measure_finds_object_offset(setup, obj_m):
    skills, world, eyes = setup
    world.obj_m = np.array(obj_m)
    with eyes() as e:
        fwd, left = tg.measure(skills, e, "remote")
    assert fwd == pytest.approx(obj_m[0] * 100, abs=0.1)
    assert left == pytest.approx(obj_m[1] * 100, abs=0.1)


def test_grab_shifts_taught_pose(setup, monkeypatch):
    skills, world, eyes = setup
    world.obj_m = np.array([0.02, -0.01])
    asked = {}

    def fake_poses(obj, fwd, left, preset):
        asked["off"] = (fwd, left)
        return {"above": 1}, {"down": 1}

    monkeypatch.setattr(tg, "poses", fake_poses)
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert ok and why == ""
    assert asked["off"] == pytest.approx((2.0, -1.0), abs=0.1)
    assert skills.picked == ({"above": 1}, {"down": 1})


def test_fixed_clear_shifts_only_descent(setup, monkeypatch):
    """12-14 한쪽 핀레이: 고정 손가락 여유만큼 앞으로 더 옮겨 내려감 (잰 값은 그대로)"""
    skills, world, eyes = setup
    world.obj_m = np.array([0.02, -0.01])
    asked = {}

    def fake_poses(obj, fwd, left, preset):
        asked["off"] = (fwd, left)
        return {"above": 1}, {"down": 1}

    monkeypatch.setattr(tg, "poses", fake_poses)
    monkeypatch.setattr(tg, "fixed_clear_cm", lambda preset: 0.5)
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert ok
    assert asked["off"] == pytest.approx((2.5, -1.0), abs=0.1)
    assert info["offset_cm"] == pytest.approx([2.0, -1.0], abs=0.1)  # 기록하는 잰 값에는 안 섞임
    assert info["fixed_clear_cm"] == 0.5


def test_fixed_clear_reads_preset():
    assert REAL_FIXED_CLEAR({}) == 0.0
    assert REAL_FIXED_CLEAR({"fixed_clear_cm": 0.8}) == 0.8


def test_preset_does_not_leak(setup, monkeypatch):
    import arm_skills

    skills, world, eyes = setup
    before = arm_skills.DESCEND_OPEN
    monkeypatch.setattr(tg, "poses", lambda *a: ({}, {}))
    tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert arm_skills.DESCEND_OPEN == before


def test_too_far_does_not_grab(setup):
    skills, world, eyes = setup
    world.obj_m = np.array([0.045, 0.0])  # 한계 4cm 밖
    ok, why, _ = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "too_far") and skills.picked is None


def test_not_seen_or_cut_does_not_grab(setup):
    skills, world, eyes = setup
    world.seen = False
    assert tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)[1] == "not_seen"
    world.seen, world.twin = True, True  # 비슷한 무늬가 두 곳 → 헷갈리니 안 집음
    assert tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)[1] == "not_seen"
    assert skills.picked is None


@pytest.mark.parametrize("marks", ["none", "far"])
def test_pattern_without_tapes_does_not_grab(setup, monkeypatch, marks):
    """12-15 실물: 무늬 찾기가 충전기를 리모컨으로 잡음 → 같은 사진에 흰 테이프 두 개가 그 자리에 없으면 안 집음"""
    skills, world, eyes = setup
    world.obj_m = np.array([0.01, 0.0])  # 4cm 안 (예전엔 그대로 내려갔을 자리)
    real = tg._mark_pairs

    def fake_pairs(frame):
        if marks == "none":
            return
        for (u, v), pts in real(frame):
            yield (u + 100.0, v), pts  # 테이프 쌍이 모두 무늬 점에서 100px 떨어진 곳

    monkeypatch.setattr(tg, "_mark_pairs", fake_pairs)
    monkeypatch.setattr(
        tg, "MARK_SKIP_SCORE", 1.01
    )  # 가짜 사진은 무늬 점수가 거의 1 → 점수 생략 길을 막고 테이프 확인만 봄
    ok, why, _ = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "not_seen") and skills.picked is None


def test_high_score_skips_tape_check(setup, monkeypatch):
    """12-16 흰 바닥 · 어두운 곳: 테이프가 안 보여도 무늬 점수가 MARK_SKIP_SCORE 이상이면 리모컨으로 인정"""
    skills, world, eyes = setup
    world.obj_m = np.array([0.01, 0.0])
    monkeypatch.setattr(tg, "_mark_pairs", lambda frame: iter(()))  # 테이프 하나도 안 보임
    ok, rep_why, rep = tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert ok and rep["offset_cm"] == pytest.approx([1.0, 0.0], abs=0.15)


def test_marks_agree_threshold():
    """흰 테이프 가운데가 무늬 점에서 MARK_CONFIRM_PX 안이면 인정"""
    img = FakeCam(None).latest()[0]
    import cv2

    th, tw = TEXTURE.shape
    img[100 : 100 + th, 200 : 200 + tw] = cv2.cvtColor(TEXTURE, cv2.COLOR_GRAY2BGR)
    mid = (200 + tw / 2, 100 + th / 2)  # 테이프 두 개 가운데
    assert tg._marks_agree(img, mid)[0]
    assert tg._marks_agree(img, (mid[0] + tg.MARK_CONFIRM_PX - 5, mid[1]))[0]
    assert not tg._marks_agree(img, (mid[0] + tg.MARK_CONFIRM_PX + 10, mid[1]))[0]


def _band_scene(glare=True, band=True):
    """회색 바닥 + 노란 띠 리모컨 조각(위아래 흰 테이프) + 바닥 반사점 (12-16 실물 흉내)"""
    import cv2

    img = np.full((480, 640, 3), (175, 178, 180), np.uint8)  # 밝은 회색 바닥
    cv2.rectangle(img, (240, 200), (340, 360), (40, 40, 40), -1)  # 검은 리모컨
    if band:
        cv2.rectangle(img, (265, 200), (315, 360), (90, 210, 225), -1)  # 노란 띠 (BGR)
    for y in (215, 345):
        cv2.circle(img, (290, y), 13, (245, 245, 245), -1)  # 흰 테이프 두 개
    if glare:
        cv2.circle(img, (120, 300), 30, (250, 250, 250), -1)  # 큰 바닥 반사 (가장 큰 덩어리)
    return img


def test_band_pair_preferred_over_glare(monkeypatch):
    """12-16: 반사점이 더 커서 첫 쌍이 '테이프+반사' 여도 노란 띠 쌍을 고름"""
    monkeypatch.setattr(tg, "BAND_HSV", (15, 40, 35, 140))
    img = _band_scene()
    mid, _ = tg.find_grip_marks(img)
    assert mid == pytest.approx((290, 280), abs=3)
    assert tg._marks_agree(img, (292, 282))[0]
    assert not tg._marks_agree(img, (205, 258))[0]  # 테이프+반사 쌍 가운데 → 인정 안 함


def test_ref_needs_band_pair(monkeypatch):
    """노란 띠가 없으면(바닥 반사 쌍뿐) 기준 기록용 찾기는 None"""
    monkeypatch.setattr(tg, "BAND_HSV", (15, 40, 35, 140))
    img = _band_scene(band=False)
    assert tg.find_grip_marks(img, band_only=True) is None
    assert tg.find_grip_marks(img) is not None  # 예전 방식(첫 쌍)은 그대로


def test_real_taught_pose_can_shift_3cm():
    """실제 리모컨 가르친 자세로 ±3cm 옮긴 자세를 계산할 수 있나 (팔 가동범위 안)"""
    import json

    preset = json.loads((tg.PRESET_DIR / "remote.json").read_text(encoding="utf-8"))
    for fwd, left in [(3, 0), (-3, 0), (0, 3), (0, -3)]:
        above, down = tg.poses("remote", fwd, left, preset)
        assert set(down) == set(above)


def test_ref_uses_white_marks_as_grip_point(setup):
    """기준의 집는 점 = 흰 테이프 두 개의 가운데 (12-11: 버튼 무늬 한 점은 집는 점과 7cm 떨어져 돌면 비껴감)"""
    import json

    data = json.loads(tg.ref_file("remote").read_text(encoding="utf-8"))
    assert data["rules"] == ["marks", "marks"]
    assert np.allclose(data["ref_px"], REF_PX, atol=1.0)


@pytest.mark.parametrize("angle", [15.0, -20.0])
def test_turned_object_still_measured_at_grip_point(setup, angle):
    """집는 점을 중심으로 돌아가도 위치는 그대로 맞고, 각도도 잼 (지렛대 오차 없음)"""
    skills, world, eyes = setup
    world.obj_m, world.angle = np.array([0.015, -0.01]), angle
    with eyes() as e:
        fwd, left = tg.measure(skills, e, "remote")
        assert e.angle == pytest.approx(-angle, abs=3)  # 사진을 반대로 돌려서 맞춤
    assert (fwd, left) == pytest.approx((1.5, -1.0), abs=0.15)


def test_too_turned_does_not_grab(setup):
    skills, world, eyes = setup
    world.angle = 25.0  # 찾기는 하지만 20° 넘음 → 안 집음
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "turned") and skills.picked is None


def test_choose_rules():
    assert tg.choose_rules(set()) == ("center", "center")
    assert tg.choose_rules({"left"}) == ("x2", "center")
    assert tg.choose_rules({"right", "bottom"}) == ("x1", "y1")
    assert tg.choose_rules({"left", "right"}) is None


@pytest.mark.parametrize("angle", [-55.0, -35.0, 35.0, 55.0])
def test_diagonal_remote_reports_angle_without_grasp(setup, angle):
    skills, world, eyes = setup
    world.angle = angle
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "turned")
    assert skills.picked is None
    assert info["report"] == {"angle": pytest.approx(angle, abs=2.6)}


def test_measure_rechecks_angle_at_narrow_search_limit(setup, monkeypatch):
    skills, world, eyes = setup
    world.angle = 35.0
    original = tg.match_template

    def match(frame, tpl, offset, angles):
        if angles == tg.TPL_ANGLES:
            return tuple(world.px()), 0.7, None, -25.0
        return original(frame, tpl, offset, angles)

    monkeypatch.setattr(tg, "match_template", match)
    monkeypatch.setattr(tg, "_save_measure_shot", lambda *_: None)
    measured, reason, report = tg.measure_only(
        skills, "remote", eyes_factory=eyes, log=lambda *a: None
    )
    assert (measured, reason) == (False, "turned")
    assert report == {"angle": pytest.approx(35.0, abs=2.6)}
    assert skills.picked is None


def test_diagonal_pattern_without_yellow_band_reports_nothing(setup, monkeypatch):
    skills, world, eyes = setup
    world.angle = 35.0
    monkeypatch.setattr(tg, "BAND_HSV", (15, 40, 35, 140))
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "not_seen")
    assert info["report"] == {} and skills.picked is None


@pytest.mark.parametrize("angle", [65.0, 70.0])
def test_angle_outside_search_range_reports_nothing(setup, angle):
    skills, world, eyes = setup
    world.angle = angle
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "not_seen")
    assert info["report"] == {} and skills.picked is None


def test_diagonal_frames_with_conflicting_angles_are_rejected(setup, monkeypatch):
    skills, world, eyes = setup
    original = FakeCam.latest

    def alternating(self):
        world.angle = 35.0 if self.n % 2 else -35.0
        return original(self)

    monkeypatch.setattr(FakeCam, "latest", alternating)
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert (ok, why) == (False, "not_seen")
    assert info["report"] == {} and skills.picked is None


def test_real_measure_goals_keep_camera_angle():
    """진짜 리모컨 자세: 재는 자세 5곳의 집게(=카메라) 방향 차이가 작아야 함 (예전 reach 는 2.7° 바뀜)"""
    import json

    from soarm.kinematics import frames
    from taught_poses import _rot_err, raw_to_deg

    preset = json.loads((tg.PRESET_DIR / "remote.json").read_text(encoding="utf-8"))
    _, down = tg.poses("remote", 0, 0, preset)
    R0 = frames(raw_to_deg(down).astype(float))[-1][1][:3, :3]
    for d in [(0, 0), (0.02, 0), (-0.02, 0), (0, 0.02), (0, -0.02)]:
        T = frames(raw_to_deg(REAL_MEASURE_GOALS("remote", *d)).astype(float))[-1][1]
        assert (
            np.degrees(np.linalg.norm(_rot_err(R0, T[:3, :3]))) < 3.0
        )  # 12-11: 왼쪽 4cm 재는 자세에서 최대 2.8° (좌우 = 리모컨 길이 방향이라 여유 큼)


# ── B안 (12-11 GPT): 15cm 에서 한 번 재면 팔 오차(명령보다 덜 감 · 늘 어긋남)가 그대로 남음 → 가까이 다시 보고 고치기 ──
def _fake_poses(monkeypatch):
    asked = {}

    def fake_poses(obj, fwd, left, preset):
        asked["off"] = (fwd, left)
        return {"above": 1}, {"down": 1}

    monkeypatch.setattr(tg, "poses", fake_poses)
    return asked


def test_ref_also_records_fine_view(setup):
    import json

    data = json.loads(tg.ref_file("remote").read_text(encoding="utf-8"))
    assert "fine" in data
    assert np.allclose(data["fine"]["J"], J_FINE, rtol=0.05)
    assert np.allclose(data["fine"]["ref_px"], REF_FINE, atol=1.0)
    assert tg.grab_mode("remote") == "servo"


def test_servo_fixes_arm_that_moves_short(setup, monkeypatch):
    """팔이 명령의 80% 만 감: 한 번 재기는 3cm 앞을 2.4cm 로 내려가 0.6cm 어긋남 (12-11 앞3 실패와 같은 모양).
    B안은 가까이에서 보고 고쳐 실제 집는 곳이 0.3cm 안"""
    skills, world, eyes = setup
    asked = _fake_poses(monkeypatch)
    world.obj_m = np.array([0.03, 0.01])
    skills.scale = 0.8
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None, mode="coarse")
    assert (
        ok and np.hypot(*(0.8 * np.array(asked["off"]) - [3.0, 1.0])) > 0.5
    )  # 한 번 재기: 0.6cm 넘게 빗나감
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None, mode="servo")
    assert ok and why == ""
    assert np.hypot(*(0.8 * np.array(asked["off"]) - [3.0, 1.0])) <= 0.3  # B안: 0.3cm 안
    assert info["coarse_cm"] == pytest.approx([3.0, 1.0], abs=0.1)


def test_servo_gives_up_instead_of_guessing(setup, monkeypatch):
    """팔이 아주 덜 가서 2번 고쳐도 안 맞으면 내려가지 않음 (GPT: 추측으로 내려가지 않기)"""
    skills, world, eyes = setup
    _fake_poses(monkeypatch)
    world.obj_m = np.array([0.01, 0.0])
    skills.scale = 0.3
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None, mode="servo")
    assert not ok and why in ("servo", "too_far")
    assert skills.picked is None


def test_mode_none_grabs_taught_pose_without_camera(setup, monkeypatch):
    """A안: 카메라 안 켜고 가르친 자세 그대로"""
    skills, world, _eyes = setup
    asked = _fake_poses(monkeypatch)

    def no_eyes():
        raise AssertionError("A안은 카메라를 켜지 않아요")

    ok, why, info = tg.grab(
        skills, "remote", eyes_factory=no_eyes, log=lambda *a: None, mode="none"
    )
    assert ok and asked["off"] == (0, 0) and info["mode"] == "none"


def test_grab_mode_file(setup, monkeypatch, tmp_path):
    monkeypatch.setattr(tg.config, "DATA_DIR", tmp_path)
    (tmp_path / "grab_mode.txt").write_text("none\n", encoding="utf-8")
    assert tg.grab_mode("remote") == "none"
    (tmp_path / "grab_mode.txt").write_text("wrong", encoding="utf-8")
    with pytest.raises(tg.TaughtGrabError):
        tg.grab_mode("remote")


# ── 12-14 곰인형: locate=yolo (흰 테이프 대신 모델 상자 가운데) ──
class TeddyFinder(FakeFinder):
    def detect(self, frame):
        return [dict(d, name="teddy") for d in super().detect(frame)]


@pytest.fixture
def teddy(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(tg, "REF_DIR", tmp_path / "ref")
    pdir = tmp_path / "presets"
    pdir.mkdir()
    (pdir / "teddy.json").write_text(json.dumps({"locate": "yolo"}), encoding="utf-8")
    monkeypatch.setattr(tg, "PRESET_DIR", pdir)
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    skills = FakeSkills()
    world = FakeWorld(skills)

    def eyes():
        return tg.WristEyes(
            log=lambda *a: None,
            make_camera=lambda: FakeCam(world),
            make_finder=lambda: TeddyFinder(world),
        )

    with eyes() as e:
        data = tg.record_ref(skills, e, "teddy", log=lambda *a: None)
    return skills, world, eyes, data


def test_teddy_ref_uses_model_box_not_tape(teddy):
    _, _, _, data = teddy
    assert data["locate"] == "yolo" and "pattern" not in data and "fine" not in data
    assert np.allclose(data["J"], J_TRUE, atol=1)
    assert np.allclose(data["ref_px"], REF_PX, atol=0.5)


@pytest.mark.parametrize("obj_m", [(0.02, 0.0), (0.0, -0.03)])
def test_teddy_measure_offset(teddy, obj_m):
    skills, world, eyes, _ = teddy
    world.obj_m = np.array(obj_m)
    with eyes() as e:
        fwd, left = tg.measure(skills, e, "teddy")
    assert fwd == pytest.approx(obj_m[0] * 100, abs=0.2)
    assert left == pytest.approx(obj_m[1] * 100, abs=0.2)


def test_teddy_not_seen_returns_none(teddy):
    skills, world, eyes, _ = teddy
    world.seen = False
    with eyes() as e:
        assert tg.measure(skills, e, "teddy") is None


def test_teddy_servo_falls_back_to_coarse(teddy):
    assert tg.grab_mode("teddy", "servo") == "coarse"
    assert tg.locate_mode("remote") == "tape"


def _teddy_world(tmp_path, monkeypatch, **kw):
    import json

    monkeypatch.setattr(tg, "REF_DIR", tmp_path / "ref")
    pdir = tmp_path / "presets"
    pdir.mkdir()
    (pdir / "teddy.json").write_text(json.dumps({"locate": "yolo"}), encoding="utf-8")
    monkeypatch.setattr(tg, "PRESET_DIR", pdir)
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    skills = FakeSkills()
    world = FakeWorld(skills, **kw)

    def eyes():
        return tg.WristEyes(
            log=lambda *a: None,
            make_camera=lambda: FakeCam(world),
            make_finder=lambda: TeddyFinder(world),
        )

    return skills, world, eyes


def test_teddy_ref_uses_far_edge_when_one_side_cut(tmp_path, monkeypatch):
    """12-14 실물: 누운 곰인형은 22cm 에서도 한쪽(모자)이 화면 끝 → 반대쪽 끝(x2)을 재서 기준 · 측정"""
    skills, world, eyes = _teddy_world(tmp_path, monkeypatch, cut=True)
    with eyes() as e:
        data = tg.record_ref(skills, e, "teddy", log=lambda *a: None)
    assert data["rules"] == ["x2", "center"]
    assert np.allclose(data["J"], J_TRUE, atol=1)
    world.obj_m = np.array([0.0, 0.02])
    with eyes() as e:
        fwd, left = tg.measure(skills, e, "teddy")
    assert fwd == pytest.approx(0, abs=0.2) and left == pytest.approx(2, abs=0.2)


def test_margin_rules():
    shape = (640, 480)
    assert tg.margin_rules([6, 177, 366, 373], shape) == ("x2", "center")  # 12-14 실물 상자
    assert tg.margin_rules([100, 200, 380, 400], shape) == ("center", "center")
    assert tg.margin_rules([120, 200, 470, 400], shape) == ("x1", "center")
    assert tg.margin_rules([40, 200, 440, 400], shape) is None  # 양쪽 다 빠듯 → 거부


def test_teddy_ref_saves_photo_on_fail(tmp_path, monkeypatch):
    skills, world, eyes = _teddy_world(tmp_path, monkeypatch)
    calls = {"n": 0}
    real = TeddyFinder.detect

    def detect(self, frame):  # 가운데 기록 뒤엔 안 보임 → x+ 에서 실패
        calls["n"] += 1
        return real(self, frame) if calls["n"] <= 10 else []

    monkeypatch.setattr(TeddyFinder, "detect", detect)
    with eyes() as e:
        with pytest.raises(tg.TaughtGrabError):
            tg.record_ref(skills, e, "teddy", log=lambda *a: None)
    assert list((tmp_path / "ref").rglob("teddy_fail_*.jpg"))


def test_measure_up_per_object(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(tg, "PRESET_DIR", tmp_path)
    (tmp_path / "teddy.json").write_text(json.dumps({"measure_up": 0.22}), encoding="utf-8")
    (tmp_path / "remote.json").write_text(json.dumps({}), encoding="utf-8")
    assert tg.measure_up("teddy") == 0.22
    assert tg.measure_up("remote") == tg.MEASURE_UP


def test_rise_to_measure_does_not_swing_into_car(monkeypatch):
    """12-14 영상: 곰인형 위 → 22cm 재는 자세에서 '손목 먼저' 가 손끝을 차 앞 카메라 쪽(앞 7cm)으로 휘게 함"""
    import json

    import arm_skills
    from arm_ik import TICKS_PER_DEG

    monkeypatch.setattr(tg, "measure_goals", REAL_MEASURE_GOALS)
    pre = json.loads((tg.PRESET_DIR / "teddy.json").read_text(encoding="utf-8"))
    above, _ = tg.poses("teddy", 0, 0, pre)
    goal = tg.measure_goals("teddy", 0, 0, tg.APPROACH_UP)
    order, _ = arm_skills.safest_fold_order(above, goal, avoid_car=True)
    assert order != [[4], [3], [1, 2, 5]]
    to_q = lambda raw: np.array([(raw[s] - 2048) / TICKS_PER_DEG for s in range(1, 6)])  # noqa: E731
    q, clear = to_q(above), 99.0
    for g in order:
        t_ = q.copy()
        for s in g:
            t_[s - 1] = (goal[s] - 2048) / TICKS_PER_DEG
        clear = min(
            [clear] + [arm_skills._car_clear_cm(q + (t_ - q) * t) for t in np.linspace(0, 1, 40)]
        )
        q = t_
    assert clear >= arm_skills.CAR_CLEAR_CM - 0.5


def test_avoid_car_refuses_when_every_order_swings(monkeypatch):
    import arm_skills

    monkeypatch.setattr(
        arm_skills, "_car_clear_cm", lambda q: 1.0 if 1 < q[3] < 40 else 99.0
    )  # 가는 길 가운데에서만 차 쪽
    start = {s: 2048 for s in range(1, 6)}
    goal = {**start, 4: 2600}
    with pytest.raises(arm_skills.CarZoneError):
        arm_skills.safest_fold_order(start, goal, avoid_car=True)


def test_measure_settles_like_ref_and_skips_when_sagging(teddy, monkeypatch):
    """12-15: 집을 때 measure 도 기준처럼 settle=True. 못 맞추면 None + sag (집지 않음)"""
    skills, world, eyes, _ = teddy
    seen = []
    real = tg._go_measure

    def spy(*a, **k):
        seen.append(k.get("settle"))
        return real(*a, **k)

    monkeypatch.setattr(tg, "_go_measure", spy)
    with eyes() as e:
        assert tg.measure(skills, e, "teddy") is not None
    assert seen and seen[0] is True

    def sag(*a, **k):
        raise tg.TaughtGrabError("처짐")

    monkeypatch.setattr(tg, "_go_measure", sag)
    with eyes() as e:
        assert tg.measure(skills, e, "teddy") is None
        assert e.sag is True


# ---- 12-16 차 쪽: grab 실패 답의 잰 값 · measure (재기만) ----


def test_measure_only_reports_and_holds(setup, monkeypatch):
    """재기만: 집지 않고 잰 값(앞·왼·각도) + 재는 자세 위 2cm 로 들어 둠"""
    skills, world, eyes = setup
    world.obj_m = np.array([0.015, -0.01])
    held_goals = []
    real = tg.measure_goals
    monkeypatch.setattr(
        tg,
        "measure_goals",
        lambda obj, dx=0.0, dy=0.0, extra_up=0.0: (
            held_goals.append(extra_up),
            real(obj, dx, dy, extra_up),
        )[1],
    )
    ok, why, rep = tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert ok and why == ""
    assert rep["offset_cm"] == pytest.approx([1.5, -1.0], abs=0.15)
    assert rep["angle"] == 0.0  # 0° 도 잰 값이라 들어감
    assert skills.picked is None  # 집지 않음
    assert skills.moves[-1].startswith("들어 두기")
    assert held_goals[-1] == tg.HOLD_UP


def test_measure_only_held_skips_unfold(setup):
    """이미 들어 둔 자세면 move_safely(접힘에서 펴기) 없이 바로 내려와 잼"""
    skills, world, eyes = setup
    calls = []
    skills.move_safely = lambda goals, label, speed=None, avoid_car=False: calls.append(label)
    tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None, held=True)
    assert calls == []
    tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None, held=False)
    assert len(calls) == 1


def test_measure_only_not_seen(setup):
    skills, world, eyes = setup
    world.seen = False
    ok, why, rep = tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert not ok and why == "not_seen" and rep == {}
    assert skills.moves[-1].startswith("들어 두기")  # 못 봐도 들어 둠 (차가 맞춰 다시 measure)


@pytest.mark.parametrize("img_deg", [10.0, -15.0])
def test_angle_sign_follows_image_rotation(setup, img_deg):
    """사진 속 물건이 반시계(+)로 돌면 차에 + 로 보냄 (카메라 반전 없다는 가정 — 실물로 확정할 것)"""
    skills, world, eyes = setup
    world.angle = img_deg
    ok, _, rep = tg.measure_only(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert ok
    assert rep["angle"] == pytest.approx(img_deg, abs=2.6)  # 무늬 찾기는 2.5° 간격


def test_grab_failure_keeps_report(setup):
    """너무 멀어 안 집어도 답에 잰 값이 감 (차가 맞춰 서려고)"""
    skills, world, eyes = setup
    world.obj_m = np.array([0.045, 0.0])  # 한계 4cm 밖 (화면 안)
    ok, why, info = tg.grab(skills, "remote", eyes_factory=eyes, log=lambda *a: None)
    assert not ok and why == "too_far"
    assert info["report"]["offset_cm"] == pytest.approx([4.5, 0.0], abs=0.2)
    assert "angle" in info["report"]
