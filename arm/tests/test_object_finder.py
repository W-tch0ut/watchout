"""팔 물체 인식기(ObjectFinder): 칩은 구간 동안만 잡고, 못 잡으면 ChipBusy — 진짜 칩 없이 가짜로 확인."""

import numpy as np
import pytest

from vision import object_finder as of


class FakeChipDetector:
    """HailoDetector 흉내: busy 번 만큼 열기에 실패한 뒤 열림"""

    def __init__(self, busy=0):
        self.busy, self.opens, self.closes, self.detects = busy, 0, 0, 0
        self.is_open = False

    def open(self):
        self.opens += 1
        if self.busy > 0:
            self.busy -= 1
            raise RuntimeError("HAILO_OUT_OF_PHYSICAL_DEVICES")  # 다른 프로그램이 칩 사용 중
        self.is_open = True

    def detect(self, frame):
        assert self.is_open, "칩이 열려 있지 않은데 인식함"
        self.detects += 1
        return [
            {"name": "cup", "conf": 0.9, "box": (0, 0, 1, 1), "center": (0.5, 0.5), "area": 0.1}
        ]

    def close(self):
        if self.is_open:
            self.closes += 1
        self.is_open = False


FRAME = np.zeros((8, 8, 3), dtype=np.uint8)


def make(det, retries=3):
    return of.ObjectFinder(backend="hailo", retries=retries, retry_wait=0, make_hailo=lambda: det)


def test_session_holds_chip_once_for_many_frames():
    det = FakeChipDetector()
    f = make(det)
    with f.session():
        for _ in range(5):  # 위치 맞춤 투표 5장 = 칩은 한 번만 엶
            f.detect(FRAME)
        assert det.is_open
    assert det.opens == 1 and det.detects == 5
    assert not det.is_open and det.closes == 1  # 구간이 끝나면 돌려줌


def test_retry_then_open():
    det = FakeChipDetector(busy=2)  # 두 번 실패 뒤 열림
    f = make(det, retries=3)
    with f.session():
        f.detect(FRAME)
    assert det.opens == 3


def test_chip_busy_raises_before_anything():
    det = FakeChipDetector(busy=99)
    f = make(det, retries=3)
    entered = []
    with pytest.raises(of.ChipBusy):
        with f.session():
            entered.append(1)  # 여기(팔 동작)까지 오면 안 됨
    assert entered == [] and det.opens == 3 and not det.is_open


def test_chip_returned_on_error():
    det = FakeChipDetector()
    f = make(det)
    with pytest.raises(ValueError):
        with f.session():
            f.detect(FRAME)
            raise ValueError("팔 오류")
    assert not det.is_open  # 오류가 나도 칩은 돌려줌


def test_detect_outside_session_opens_and_closes():
    det = FakeChipDetector()
    f = make(det)
    assert f.detect(FRAME)[0]["name"] == "cup"
    assert det.opens == 1 and not det.is_open  # 점검용 한 장: 열고 바로 닫음


def test_nested_session_opens_once():
    det = FakeChipDetector()
    f = make(det)
    with f.session():
        with f.session():
            f.detect(FRAME)
        assert det.is_open  # 안쪽 구간이 끝나도 바깥 구간 동안은 유지
    assert det.opens == 1 and not det.is_open


def test_cpu_backend_never_touches_chip():
    class Cpu:
        names = ["cup"]

        def detect(self, frame):
            return []

    f = of.ObjectFinder(backend="cpu", make_cpu=Cpu)
    with f.session():
        assert f.detect(FRAME) == []
    assert f.names == ["cup"]


def test_auto_picks_cpu_without_chip(monkeypatch):
    monkeypatch.setattr(
        of.importlib.util, "find_spec", lambda name: None
    )  # hailo_platform 없음 (PC)
    assert of.pick_backend("auto") == "cpu"
    assert of.pick_backend("hailo") == "hailo"
