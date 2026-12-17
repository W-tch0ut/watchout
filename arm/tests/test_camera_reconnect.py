"""카메라 USB 가 빠졌다 다시 꽂히는 상황을 가짜 카메라로 흉내 내는 시험 (진짜 카메라 필요 없음)."""

import time

import numpy as np

import vision.camera as camera_mod


class FakeCap:
    """가짜 카메라: plugged["on"] 이 False 면 사진 읽기 실패 (= USB 빠짐)"""

    def __init__(self, plugged):
        self.plugged = plugged

    def read(self):
        time.sleep(0.01)
        if not self.plugged["on"]:
            return False, None
        return True, np.zeros((4, 4, 3), np.uint8)

    def set(self, *a):
        return True

    def release(self):
        pass


def test_reconnect_and_stale(monkeypatch):
    plugged = {"on": True}
    opened = []

    def fake_open(source, size=(640, 480)):
        if not plugged["on"]:
            raise RuntimeError("없음")  # 빠진 동안은 열기도 실패
        opened.append(1)
        return FakeCap(plugged)

    monkeypatch.setattr(camera_mod, "open_capture", fake_open)
    monkeypatch.setattr(camera_mod.Camera, "FAIL_REOPEN_S", 0.2)
    monkeypatch.setattr(camera_mod.Camera, "REOPEN_EVERY_S", 0.2)
    cam = camera_mod.Camera("0", rotate=0, log=lambda *a: None).start()
    assert cam.latest(max_age=1.0)[0] is not None  # 처음엔 새 사진

    plugged["on"] = False  # USB 빠짐
    time.sleep(0.6)
    assert cam.connected is False  # 끊김을 알아챔
    assert cam.latest(max_age=0.3)[0] is None  # 오래된 사진은 안 줌
    assert cam.latest()[0] is not None  # max_age 없으면 예전처럼 마지막 사진 (기존 사용처 안 깨짐)

    plugged["on"] = True  # 다시 꽂음
    time.sleep(0.6)
    assert cam.connected and cam.reconnects == 1
    assert cam.latest(max_age=0.3)[0] is not None  # 새 사진이 다시 옴
    assert len(opened) == 2
    cam.stop()


def test_aligner_skips_stale_frames():
    """사진 번호가 None(오래된 사진)인 결과는 투표에 안 들어감 → 새 사진 5장만 셈"""
    from vision.grip_align import GripAligner

    ids = iter([None, None, 1, 2, 3, 4, 5])
    cur = {"id": None}

    def look():
        cur["id"] = next(ids)
        return [] if cur["id"] is None else [{"name": "cup", "box": (10, 10, 20, 20)}]

    al = GripAligner(
        look,
        calib={"target_px": [15, 15]},
        log=lambda *a: None,
        frame_gap=0,
        frame_id=lambda: cur["id"],
    )
    samples = al._fresh_samples(["cup"])
    assert len(samples) == 5 and all(samples)  # 빈 표 없이 5장 모두 컵
