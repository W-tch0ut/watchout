"""출동 영상 녹화 (#199): 낙상 신호를 받은 때부터 처음 5분 동안 팔 손목 카메라를 녹화한다.

언제 녹화하고 무엇을 남기나 (2026-12-08 팀 합의, #199·#200)
- 낙상 신호를 받으면 시작한다. 쓰러짐이 **확정**되면 시작부터 **5분**까지 찍는다
  (2026-12-08 주영님과 합의, 처음엔 판단 뒤 30초였음). 확정이 아니면 그 자리에서 끝낸다.
  결과가 안 와도 5분에서 끊는다.
- 쓰러짐이 **확정**이면 보낼 칸(outbox)에 옮겨 둔다. 서버로 올리는 일은 SW팀 모듈이 맡는다(#200).
  모듈이 생기기 전에는 outbox에 **하루**만 두고 지운다(올릴 길이 없는 영상을 오래 두지 않게).
- 확정이 아니면(낙상 아님·확인 실패) **바로 지운다**.
- 화면마다 왼쪽 아래에 한국 시간 날짜·시간을 찍는다(블랙박스처럼, `video_stamp`).
- 녹화 중인 파일은 차 안의 작업 칸(work)에만 둔다. 노드가 죽어서 남은 작업 파일은
  다음에 켤 때 지운다 (확정인지 모르는 영상이라 남기지 않는다).

시간 판단(`ClipPlan`)과 파일 다루기(`DispatchRecorder`)를 나눠, 카메라·OpenCV 없이 테스트한다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

import numpy as np

from car.video_stamp import KST, stamp_time

CLIP_S = 300.0  # 확정이면 낙상 신호부터 이만큼 찍는다 (한 영상 최대 길이)
FRAMES_PER_S = 10  # 팔 카메라가 1초에 10장 보낸다
FRAME_INTERVAL_S = 1.0 / FRAMES_PER_S
# 화면이 늦게 오면 앞 화면을 이만큼까지 되풀이해 실제 시간과 맞춘다 (5초).
# 2026-12-08 실물: 팔 카메라가 1초에 약 8장 와서 37초가 30.8초 영상으로 빨리 감겼다.
MAX_REPEAT = 5 * FRAMES_PER_S
OUTBOX_KEEP_S = 24 * 3600.0  # 올릴 모듈(#200)이 가져가기 전까지 outbox에 두는 최대 시간
FOURCC = "avc1"  # H.264. 차 컨테이너 OpenCV 4.5.4에서 확인 (2026-12-08)
FASTSTART_TIMEOUT_S = 60.0
CLIP_SUFFIX = ".mp4"
_DIR_MODE = 0o700  # 영상 칸은 차 사용자만 읽는다


@dataclass
class ClipPlan:
    """한 출동 영상의 시간 판단. 시간은 time.monotonic() 초."""

    started_at: float
    result_at: float | None = None
    confirmed: bool = False

    def on_result(self, now: float, confirmed: bool) -> None:
        if self.result_at is None:  # 첫 결과만 믿는다
            self.result_at = now
            self.confirmed = confirmed

    def is_over(self, now: float) -> bool:
        if self.result_at is not None and not self.confirmed:
            return True  # 확정이 아니면 더 찍지 않는다 (영상은 지운다)
        return now - self.started_at >= CLIP_S

    @property
    def keep(self) -> bool:
        """확정 결과가 있을 때만 남긴다. 결과 없이 5분이 지나도 지운다."""
        return self.result_at is not None and self.confirmed


class ClipWriter(Protocol):
    def write(self, frame: np.ndarray) -> None: ...

    def close(self) -> None: ...


class OpenCvClipWriter:
    """첫 화면 크기로 MP4(H.264)를 연다.

    크기가 다른 화면은 그 크기로 맞춘다 (팔 자세에 따라 화면이 세로·가로로 바뀐다).
    """

    def __init__(self, path: Path, fps: float = FRAMES_PER_S) -> None:
        self._path = path
        self._fps = fps
        self._writer = None
        self._size: tuple[int, int] | None = None

    def write(self, frame: np.ndarray) -> None:
        import cv2

        height, width = frame.shape[:2]
        if self._writer is None:
            self._size = (width, height)
            fourcc = cv2.VideoWriter_fourcc(*FOURCC)
            self._writer = cv2.VideoWriter(str(self._path), fourcc, self._fps, self._size)
            if not self._writer.isOpened():
                self._writer = None
                raise RuntimeError(f"cannot open video writer ({FOURCC})")
        if (width, height) != self._size:
            frame = cv2.resize(frame, self._size, interpolation=cv2.INTER_AREA)
        self._writer.write(frame)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()
            self._writer = None


def faststart(src: Path, dst: Path) -> bool:
    """MP4 목차(moov)를 앞으로 옮긴다 (다시 압축하지 않음).

    폰이 다 받기 전에도 재생을 시작할 수 있게 한다.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return False
    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(src), "-c", "copy"]
    cmd += ["-movflags", "+faststart", str(dst)]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=FASTSTART_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and dst.exists() and dst.stat().st_size > 0


def clip_name(wall_s: float) -> str:
    """dispatch_20261208-143341.mp4 (한국 시간, 녹화 시작 시각)."""
    return (
        "dispatch_" + datetime.fromtimestamp(wall_s, tz=KST).strftime("%Y%m%d-%H%M%S") + CLIP_SUFFIX
    )


@dataclass
class ClipOutcome:
    kept: bool
    frames: int
    path: Path | None  # 남겼으면 outbox 안의 파일


class DispatchRecorder:
    """출동 영상을 하나씩 녹화한다.

    낙상 스레드(start·on_result)와 녹화 스레드(add_frame·tick)가 같이 쓴다.
    """

    def __init__(
        self,
        root: Path,
        open_writer: Callable[[Path], ClipWriter] = OpenCvClipWriter,
        finalize: Callable[[Path, Path], bool] = faststart,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        stamp: Callable[[np.ndarray, float], np.ndarray] = stamp_time,
    ) -> None:
        self.work_dir = root / "work"
        self.outbox_dir = root / "outbox"
        self._open_writer = open_writer
        self._finalize = finalize
        self._clock = clock
        self._wall = wall
        self._stamp = stamp
        self._lock = threading.Lock()
        self._plan: ClipPlan | None = None
        self._path: Path | None = None
        self._writer: ClipWriter | None = None
        self._frames = 0
        self._next_slot = 0  # 다음에 채울 영상 칸 (녹화 시작부터 0.1초마다 한 칸)
        for folder in (self.work_dir, self.outbox_dir):
            folder.mkdir(parents=True, exist_ok=True)
            os.chmod(folder, _DIR_MODE)
        self._clear_work()
        self.prune_outbox()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._plan is not None

    def start(self) -> ClipOutcome | None:
        """새 영상을 시작한다. 이미 녹화 중이면 그 영상을 먼저 마무리하고 결과를 돌려준다."""
        with self._lock:
            previous = self._finish_locked() if self._plan is not None else None
            now = self._clock()
            self._plan = ClipPlan(started_at=now)
            self._path = self.work_dir / clip_name(self._wall())
            self._writer = None
            self._frames = 0
            self._next_slot = 0
            return previous

    def on_result(self, confirmed: bool) -> None:
        with self._lock:
            if self._plan is not None:
                self._plan.on_result(self._clock(), confirmed)

    def add_frame(self, frame: np.ndarray) -> bool:
        """날짜·시간을 찍어 지금 영상 칸까지 채운다. 쓰면 True.

        영상은 0.1초마다 한 칸이다. 이미 채운 칸에 온 화면(너무 일찍 옴)은 버리고,
        늦게 와서 빈 칸이 생기면 이 화면을 되풀이해 채운다 → 영상 길이가 실제 시간과 같다.
        """
        with self._lock:
            if self._plan is None or self._path is None:
                return False
            slot = int((self._clock() - self._plan.started_at) / FRAME_INTERVAL_S)
            if slot < self._next_slot:
                return False
            copies = min(slot - self._next_slot + 1, MAX_REPEAT)
            if self._writer is None:
                self._writer = self._open_writer(self._path)
            stamped = self._stamp(frame, self._wall())
            for _ in range(copies):
                self._writer.write(stamped)
            self._frames += copies
            self._next_slot = slot + 1
            return True

    def tick(self) -> ClipOutcome | None:
        """끝날 때가 됐으면 마무리하고 결과를 돌려준다 (녹화 스레드가 자주 부른다)."""
        with self._lock:
            if self._plan is None or not self._plan.is_over(self._clock()):
                return None
            return self._finish_locked()

    def close(self) -> ClipOutcome | None:
        """노드가 끝날 때: 녹화 중이던 영상을 지금까지로 끝맺는다 (확정이면 남기고 아니면 지움)."""
        with self._lock:
            return self._finish_locked() if self._plan is not None else None

    def abandon(self) -> ClipOutcome | None:
        """녹화가 망가졌을 때(녹화기 열기 실패 등): 확정이어도 남기지 않고 지금 영상을 버린다."""
        with self._lock:
            if self._plan is None:
                return None
            self._plan.confirmed = False
            self._plan.result_at = self._plan.result_at or self._clock()
            return self._finish_locked()

    def prune_outbox(self) -> list[Path]:
        """outbox에 하루 넘게 남은 영상을 지운다 (올릴 모듈이 가져가지 않은 것)."""
        removed = []
        cutoff = self._wall() - OUTBOX_KEEP_S
        for path in self.outbox_dir.glob("*" + CLIP_SUFFIX):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed.append(path)
            except FileNotFoundError:
                continue
        return removed

    def _finish_locked(self) -> ClipOutcome:
        plan, path, writer, frames = self._plan, self._path, self._writer, self._frames
        self._plan = self._path = self._writer = None
        self._frames = 0
        if writer is not None:
            writer.close()
        keep = plan is not None and plan.keep and frames > 0 and path is not None
        if not keep or path is None:
            if path is not None:
                path.unlink(missing_ok=True)
            return ClipOutcome(kept=False, frames=frames, path=None)
        target = self.outbox_dir / path.name
        if self._finalize(path, target):
            path.unlink(missing_ok=True)
        else:  # 목차 옮기기에 실패해도 영상은 그대로 쓸 수 있다
            path.replace(target)
        self.prune_outbox()
        return ClipOutcome(kept=True, frames=frames, path=target)

    def _clear_work(self) -> None:
        for path in self.work_dir.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)
