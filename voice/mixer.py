"""여러 소리를 하나로 섞는다 (#252 재롱잔치: 음악 + 효과음 동시에).

차 스피커(MAX98357A)는 ALSA 장치를 직접 열어서(dmix 없음) 한 번에 한 소리만 틀 수 있다.
그래서 소리마다 장치를 따로 열지 않고, 여기서 "줄"(track)마다 소리를 들고 있다가
read()로 조금씩 더해 하나의 소리로 내보낸다. 스피커 장치는 ClipSpeaker가 하나만 연다.

- 줄 이름은 자유: 효과음은 "fx", 음악은 "music"(voice/audio.py).
- 같은 줄에 새 소리를 넣으면 앞 소리를 바꾼다.
- loop=True면 끝나면 처음부터 다시, until_frames를 넘으면 멈춘다(음악이 끝없이 울리지 않게).
- finish()는 줄을 바로 끊지 않고 다음 마디 첫 박까지 틀고 끝 소리(then)로 잇는다(음악이 뚝 끊기지
  않게, 2026-12-15 사용자).
- 더해서 limit(기본 16비트 끝)을 넘으면 잘라 낸다. ClipSpeaker는 스피커 보호 MAX_VOLUME에 맞춘
  limit을 준다(효과음 + 음악을 더해도 0.8배를 넘지 않게). 찢어지지 않게 음악은 미리 작게 넣는다.

numpy 없이 표준 array만 쓴다: 차의 소리 안내 venv에는 numpy가 없다.
스레드 여러 개가 부르므로 lock으로 지킨다. 기기 없이 테스트할 수 있게 장치는 다루지 않는다.
"""

from __future__ import annotations

import array
import sys
import threading
from dataclasses import dataclass

_INT16_MIN, _INT16_MAX = -32768, 32767


@dataclass
class _Track:
    samples: array.array  # 16비트, 채널이 섞인(interleaved) 값
    loop: bool
    left_frames: int | None  # 앞으로 더 낼 수 있는 프레임 수 (None이면 끝까지)
    pos: int = 0  # 다음에 읽을 샘플 위치
    then: array.array | None = None  # 이 소리가 끝나면 이어서 틀 소리 (finish)


def _samples(data: bytes) -> array.array:
    out = array.array("h")
    out.frombytes(data)
    if sys.byteorder == "big":  # wav·장치는 little-endian
        out.byteswap()
    return out


def _bytes(samples: array.array) -> bytes:
    if sys.byteorder == "big":
        samples = array.array("h", samples)
        samples.byteswap()
    return samples.tobytes()


class Mixer:
    """줄마다 소리를 들고 있다가 read()로 더해 내보낸다."""

    def __init__(self, channels: int = 2, limit: int = _INT16_MAX) -> None:
        self._channels = channels
        self._limit = max(0, min(limit, _INT16_MAX))
        self._tracks: dict[str, _Track] = {}
        self._lock = threading.Lock()

    def play(
        self, name: str, pcm: bytes, *, loop: bool = False, until_frames: int | None = None
    ) -> None:
        """줄 name에 소리를 넣는다 (있던 소리는 바꾼다). pcm은 16비트, 이 믹서의 채널 수."""
        samples = _samples(pcm)
        samples = samples[: len(samples) - len(samples) % self._channels]  # 프레임 단위로
        with self._lock:
            if len(samples) == 0:
                self._tracks.pop(name, None)
                return
            self._tracks[name] = _Track(samples, loop, until_frames)

    def stop(self, name: str) -> None:
        with self._lock:
            self._tracks.pop(name, None)

    def finish(self, name: str, bar_frames: int, then: bytes = b"") -> None:
        """줄 name을 다음 마디 첫 박(처음부터 bar_frames의 배수 자리)까지 틀고 then으로 끝낸다.

        음악이 박자 중간에 뚝 끊기지 않게 한다. 이미 마디 첫 박이면 바로 then. then이 없으면 거기서
        조용히 끝난다. 줄이 없으면 아무것도 하지 않는다.
        """
        tail = _samples(then)
        tail = tail[: len(tail) - len(tail) % self._channels]
        with self._lock:
            track = self._tracks.get(name)
            if track is None:
                return
            played = track.pos // self._channels
            left = (-played) % bar_frames if bar_frames > 0 else 0
            if track.left_frames is not None:
                left = min(left, track.left_frames)
            track.left_frames = left
            track.then = tail if len(tail) else None
            if left == 0:
                self._next(name, track)

    def _next(self, name: str, track: _Track) -> _Track | None:
        """다 쓴 줄을 지우거나, 이을 소리(then)가 있으면 그것으로 바꾼다 (lock 안에서 부른다)."""
        if track.then is None:
            self._tracks.pop(name, None)
            return None
        nxt = _Track(track.then, loop=False, left_frames=None)
        self._tracks[name] = nxt
        return nxt

    def playing(self, name: str) -> bool:
        with self._lock:
            return name in self._tracks

    def clear(self) -> None:
        with self._lock:
            self._tracks.clear()

    @property
    def busy(self) -> bool:
        with self._lock:
            return bool(self._tracks)

    def read(self, frames: int) -> bytes:
        """다음 frames 프레임을 섞어 돌려준다. 소리가 없는 곳은 0(조용)으로 채운다."""
        n = frames * self._channels
        with self._lock:
            parts = [self._take(name, track, frames) for name, track in list(self._tracks.items())]
        parts = [p for p in parts if len(p)]
        if not parts:
            return bytes(n * 2)
        lo, hi = -self._limit, self._limit
        if len(parts) == 1:  # 하나뿐이면 더할 것 없이 (차 CPU 아끼기)
            out = parts[0]
            if self._limit < _INT16_MAX and (max(out) > hi or min(out) < lo):
                out = array.array("h", (max(lo, min(hi, v)) for v in out))
            if len(out) < n:
                out.extend([0] * (n - len(out)))
            return _bytes(out)
        total = [0] * n
        for part in parts:
            for i, v in enumerate(part):
                total[i] += v
        return _bytes(array.array("h", (max(lo, min(hi, v)) for v in total)))

    def _take(self, name: str, track: _Track, frames: int) -> array.array:
        """줄 하나에서 frames 프레임까지 꺼낸다. 다 쓴 줄은 지우거나 이을 소리로 바꾼다
        (lock 안에서 부른다). 이을 소리는 같은 블록 안에서 바로 이어 빈틈이 없다."""
        out = array.array("h")
        want_total = frames * self._channels
        while track is not None and len(out) < want_total:
            room = (want_total - len(out)) // self._channels
            if track.left_frames is not None:
                room = min(room, track.left_frames)
            want = room * self._channels
            got = 0
            while got < want:
                end = min(len(track.samples), track.pos + want - got)
                out.extend(track.samples[track.pos : end])
                got += end - track.pos
                track.pos = end
                if track.pos >= len(track.samples):
                    if not track.loop:
                        break
                    track.pos = 0
            if track.left_frames is not None:
                track.left_frames -= got // self._channels
            done = track.left_frames == 0 or (not track.loop and track.pos >= len(track.samples))
            if not done:
                break
            track = self._next(name, track)
        return out
