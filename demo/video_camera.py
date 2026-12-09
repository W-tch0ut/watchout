"""PC 데모카의 보호자 응급 영상 (#200): 실제 차 없이 출동 영상·실시간 영상을 시험한다.

실제 차에서는 차 노드(#199, 최소리)가 팔 카메라로 같은 일을 한다.
여기서는 PC 웹캠(없으면 그림)을 쓴다.
- 낙상 의심을 받으면 출동 영상 녹화 시작(`car.dispatch_recorder.DispatchRecorder`, 차와 같은 코드)
- 확인 결과를 넘기면 확정일 때만 영상을 남긴다 → `cloud.VideoService`가 서버에 올린다
- 보호자가 실시간 영상을 켜면(`wants_camera`) 웹캠 화면을 보낸다

영상은 확정된 뒤에만 밖으로 나간다 (CLAUDE.md "보안·개인정보").
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from car.dispatch_recorder import FRAME_INTERVAL_S, DispatchRecorder, faststart
from cloud.video_service import VideoService

FrameSource = Callable[[], "np.ndarray | None"]


def webcam_source() -> tuple[FrameSource, Callable[[], None]]:
    """웹캠 0번에서 한 장씩 읽는 함수와 닫는 함수. 카메라가 없으면 회색 그림을 준다."""
    import cv2

    cap = cv2.VideoCapture(0)

    def read() -> np.ndarray | None:
        if cap.isOpened():
            ok, frame = cap.read()
            if ok and frame is not None:
                return frame
        frame = np.full((480, 640, 3), 90, np.uint8)
        cv2.putText(frame, "WatchOut demo (no camera)", (60, 240), 0, 1.0, (255, 255, 255), 2)
        return frame

    return read, cap.release


def reencode_h264(src: Path, dst: Path) -> bool:
    """PC용 마무리: H.264로 다시 압축해 outbox에 둔다.

    pip OpenCV(Windows)에는 H.264 인코더(libopenh264)가 없어 다른 코덱으로 크게 저장된다
    (2026-12-09: 2분에 57MB, 서버 상한 30MB). 차 컨테이너는 H.264로 바로 저장해서 차에는 필요 없다.
    ffmpeg가 없으면 차와 같은 faststart만 한다.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return faststart(src, dst)
    cmd = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
    ]
    cmd += ["-crf", "28", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(dst)]
    try:
        done = subprocess.run(cmd, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and dst.exists() and dst.stat().st_size > 0


class DemoVideo:
    """데모카 한 대의 출동 영상·실시간 영상. MQTT 콜백·낙상 스레드에서 불러도 예외를 내지 않는다."""

    def __init__(
        self,
        root: Path,
        open_camera: Callable[[], tuple[FrameSource, Callable[[], None]]] = webcam_source,
        recorder: DispatchRecorder | None = None,
        service: VideoService | None = None,
        on_drive: Callable[[str], None] | None = None,
    ) -> None:
        """on_drive: 보호자 실시간 영상 화면 조이스틱 → drive 명령(JSON 글) (#205)."""
        self.recorder = recorder or DispatchRecorder(root, finalize=reencode_h264)
        self.service = service or VideoService(
            outbox_dir=self.recorder.outbox_dir, on_drive=on_drive
        )
        self._open_camera = open_camera
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.service.start()
        self._thread = threading.Thread(target=self._loop, name="demo-video", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        outcome = self.recorder.close()
        if outcome is not None and outcome.kept:
            self.service.on_clip_kept(outcome.path)
        self.service.close()

    # ── 낙상 스레드에서 ──

    def on_fall(self) -> None:
        """낙상 의심을 받았다: 출동 영상 녹화를 시작한다."""
        previous = self.recorder.start()
        if previous is not None and previous.kept:
            self.service.on_clip_kept(previous.path)

    def on_result(self, confirmed: bool) -> None:
        """확인 결과. 확정이 아니면 녹화를 바로 지운다."""
        self.recorder.on_result(confirmed)

    def on_auth(self, payload: bytes | str) -> None:
        """폰이 보낸 영상 토큰 (MQTT video/auth)"""
        self.service.on_auth(payload)

    # ── 카메라 스레드 ──

    def step(self, read: FrameSource) -> None:
        """한 장 읽어 녹화·실시간 영상에 넘긴다 (시험에서 직접 부른다)."""
        frame = read()
        if frame is None:
            return
        if self.recorder.active:
            self.recorder.add_frame(frame)
        if self.service.wants_camera:
            self.service.offer_frame(frame)
        outcome = self.recorder.tick()
        if outcome is not None and outcome.kept:
            self.service.on_clip_kept(outcome.path)

    @property
    def needs_camera(self) -> bool:
        return self.recorder.active or self.service.wants_camera

    def _loop(self) -> None:
        read: FrameSource | None = None
        release: Callable[[], None] | None = None
        while not self._stop.is_set():
            try:
                if self.needs_camera:
                    if read is None:
                        read, release = self._open_camera()
                    self.step(read)
                elif release is not None:  # 쓸 일이 없으면 카메라를 끈다
                    release()
                    read = release = None
            except Exception as e:  # noqa: BLE001 - 카메라 문제로 데모카가 죽지 않게
                print(f"⚠ 영상 처리 오류: {type(e).__name__}")
            time.sleep(FRAME_INTERVAL_S)
        if release is not None:
            release()
