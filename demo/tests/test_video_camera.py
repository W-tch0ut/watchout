"""PC 데모카 영상 연결 시험 (#200): 녹화기·영상 모듈은 가짜로 바꿔 끼운다."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from demo.video_camera import DemoVideo


class FakeOutcome:
    def __init__(self, kept: bool, path: Path | None) -> None:
        self.kept = kept
        self.path = path


class FakeRecorder:
    def __init__(self) -> None:
        self.active = False
        self.frames = 0
        self.results: list[bool] = []
        self.finish: FakeOutcome | None = None
        self.outbox_dir = Path("outbox")

    def start(self):
        self.active = True
        return None

    def on_result(self, confirmed: bool) -> None:
        self.results.append(confirmed)

    def add_frame(self, frame) -> bool:
        self.frames += 1
        return True

    def tick(self):
        out, self.finish = self.finish, None
        if out is not None:
            self.active = False
        return out

    def close(self):
        return None


class FakeService:
    def __init__(self) -> None:
        self.wants_camera = False
        self.offered = 0
        self.kept: list[Path] = []
        self.auth: list[bytes] = []

    def start(self) -> None: ...

    def close(self) -> None: ...

    def on_auth(self, payload) -> bool:
        self.auth.append(payload)
        return True

    def on_clip_kept(self, path) -> None:
        self.kept.append(path)

    def offer_frame(self, frame) -> bool:
        self.offered += 1
        return True


def frame():
    return np.zeros((48, 64, 3), np.uint8)


def make():
    rec, svc = FakeRecorder(), FakeService()
    return DemoVideo(Path("unused"), recorder=rec, service=svc), rec, svc


def test_평소에는_카메라를_쓰지_않는다():
    video, rec, svc = make()
    assert not video.needs_camera


def test_낙상이면_녹화하고_확정_결과를_넘긴다():
    video, rec, svc = make()
    video.on_fall()
    assert video.needs_camera
    video.step(frame)
    video.on_result(True)
    assert rec.frames == 1
    assert rec.results == [True]
    assert svc.offered == 0  # 보호자가 안 보면 실시간으로 보내지 않는다


def test_남긴_영상은_올리기_모듈에_넘긴다():
    video, rec, svc = make()
    video.on_fall()
    rec.finish = FakeOutcome(True, Path("outbox/clip.mp4"))
    video.step(frame)
    assert svc.kept == [Path("outbox/clip.mp4")]
    assert not video.needs_camera


def test_지운_영상은_넘기지_않는다():
    video, rec, svc = make()
    video.on_fall()
    rec.finish = FakeOutcome(False, None)
    video.step(frame)
    assert svc.kept == []


def test_보호자가_보면_녹화가_없어도_화면을_보낸다():
    video, rec, svc = make()
    svc.wants_camera = True
    assert video.needs_camera
    video.step(frame)
    assert svc.offered == 1
    assert rec.frames == 0


def test_토큰은_영상_모듈에_넘긴다():
    video, rec, svc = make()
    video.on_auth(b'{"token":"x"}')
    assert svc.auth == [b'{"token":"x"}']


def test_ffmpeg가_없으면_차와_같은_마무리(monkeypatch, tmp_path):
    import demo.video_camera as vc

    called = []
    monkeypatch.setattr(vc.shutil, "which", lambda name: None)
    monkeypatch.setattr(vc, "faststart", lambda s, d: called.append((s, d)) or True)
    assert vc.reencode_h264(tmp_path / "a.mp4", tmp_path / "b.mp4")
    assert called == [(tmp_path / "a.mp4", tmp_path / "b.mp4")]
