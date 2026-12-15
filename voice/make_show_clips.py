"""재롱잔치 음악(#252)을 코드로 만든다: music_show.wav (재롱 동안 반복해서 까는 음악)와
music_show_end.wav (재롱이 끝날 때 다음 마디 첫 박에 붙는 "빠-밤!" 마무리).

    python -m voice.make_show_clips --out voice/clips

소리 파일은 Git에 올리지 않는다(.gitignore).
만든 파일은 공유 드라이브와 차의 ~/watchout/voice/clips에 둔다.
재롱 효과음(팡파레·통통·펫 소리 11번)은 2026-12-11 사용자 결정으로 빼고 음악만 쓴다.

"삐롱!"(docs/car-voice.md "새로 만든 소리")과 같은 방식의 음: 48000Hz·1채널·16비트, 사인파 + 2배음
0.25, 빠르게 켜지고(4ms) 천천히 줄어듦, 최대 0.7.
- 150BPM(한 박 0.4초, car/show.py SHOW_BPM과 같음) 8마디 = 12.8초, 끝과 처음이 이어져 반복해서 튼다.
  다 장조 C → Am → F → G 두 번, 8분음 멜로디 + 베이스 + "퉁·탁·칫" 박자.
  0.5W 작은 스피커라 아주 낮은 소리는 안 들려서 북도 120Hz 위로 둔다. 저작권 걱정 없게 직접 만든 곡
"""

from __future__ import annotations

import argparse
import io
import math
import random
import struct
import wave
from pathlib import Path

RATE = 48000
# 가장 큰 값. 차는 음악을 MAX_VOLUME(0.8)배로 트니 스피커에는 0.8 × 0.98 ≈ 0.78까지 (보호 한계 안)
PEAK = 0.98
# 부드럽게 눌러 작은 소리를 키우는 세기 (tanh). 큰 북소리만 튀고 멜로디가 작게 들려서 (2026-12-15)
LOUD_DRIVE = 2.5
ATTACK_S = 0.004
HARMONIC = 0.25  # 2배음 크기
MUSIC_BPM = 150  # car/show.py SHOW_BPM과 같아야 춤이 박자에 맞는다 (테스트가 확인)
MUSIC_BARS = 8
EIGHTH_S = 60 / MUSIC_BPM / 2
R = None  # 쉼표
# 마디마다 (화음 뿌리음, 8분음 멜로디 8개). 음 높이는 MIDI 번호 (60 = 가운데 도)
SONG: tuple[tuple[int, tuple[int | None, ...]], ...] = (
    (0, (76, 79, 84, 79, 76, 79, 81, 79)),  # C
    (9, (76, 72, 76, 81, 79, 76, 72, R)),  # Am
    (5, (77, 81, 84, 81, 77, 81, 84, 86)),  # F
    (7, (83, 79, 74, 79, 83, 86, 84, R)),  # G
    (0, (84, R, 84, 83, 84, 88, 86, 84)),  # C
    (9, (81, R, 81, 79, 81, 84, 83, 81)),  # Am
    (5, (77, 79, 81, 84, 86, 84, 81, 79)),  # F
    (7, (79, 83, 86, 83, 79, 74, 79, R)),  # G → 처음 C로 이어짐
)


def tone(f0: float, f1: float, dur_s: float) -> list[float]:
    """f0 → f1로 미끄러지는 소리 하나 (크기 -1~1 근처, 끝으로 갈수록 작아짐)."""
    n = int(RATE * dur_s)
    phase = 0.0
    out = []
    for k in range(n):
        t = k / n
        f = f0 + (f1 - f0) * t
        phase += 2 * math.pi * f / RATE
        envelope = min(1.0, k / (ATTACK_S * RATE)) * (1 - t) ** 1.5
        out.append(envelope * (math.sin(phase) + HARMONIC * math.sin(2 * phase)))
    return out


def midi_hz(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def _add(buf: list[float], start: int, sound: list[float], gain: float) -> None:
    """buf의 start부터 sound를 더한다 (넘치는 끝은 처음으로 돌려 반복이 매끄럽게)."""
    n = len(buf)
    for k, v in enumerate(sound):
        buf[(start + k) % n] += gain * v


def _kick() -> list[float]:
    """퉁: 300Hz → 120Hz로 빠르게 내려가는 짧은 북 (작은 스피커에서도 들리게)."""
    return tone(300, 120, 0.12)


def _noise(dur_s: float, rng: random.Random) -> list[float]:
    """탁·칫: 빠르게 줄어드는 잡음. 이웃 값을 빼서 높은 소리만 남긴다."""
    n = int(RATE * dur_s)
    out, last = [], 0.0
    for k in range(n):
        x = rng.uniform(-1, 1)
        out.append((x - last) * (1 - k / n) ** 3)
        last = x
    return out


def show_music() -> list[float]:
    """재롱 음악 한 바퀴 (12.8초, 반복해서 튼다). 같은 코드면 늘 같은 곡 (잡음 씨앗 고정)."""
    eighth = int(RATE * EIGHTH_S)
    buf = [0.0] * (eighth * 8 * MUSIC_BARS)
    rng = random.Random(252)
    kick, snare, hat = _kick(), _noise(0.09, rng), _noise(0.025, rng)
    for bar, (root, melody) in enumerate(SONG):
        bar_start = bar * 8 * eighth
        for i, note in enumerate(melody):
            at = bar_start + i * eighth
            if note is not None:  # 멜로디: 통통 튀는 짧은 음
                _add(buf, at, tone(midi_hz(note), midi_hz(note), EIGHTH_S * 0.9), 0.5)
            # 베이스: 뿌리음과 한 옥타브 위를 번갈아 (130~250Hz)
            bass = 48 + root + (12 if i % 2 else 0)
            _add(buf, at, tone(midi_hz(bass), midi_hz(bass), EIGHTH_S * 0.95), 0.45)
            if i % 4 == 0:  # 1·3박 퉁
                _add(buf, at, kick, 0.8)
            elif i % 4 == 2:  # 2·4박 탁
                _add(buf, at, snare, 0.35)
            if i % 2 == 1:  # 엇박 칫
                _add(buf, at, hat, 0.12)
    return _louder(buf)


END_HOLD_S = 1.4  # 마무리 마지막 화음이 울리다 사라지는 시간


def show_music_end() -> list[float]:
    """재롱 끝 마무리 "빠-밤!" (약 1.8초): 첫 박에 짧은 도미솔, 한 박 뒤 길게 도미솔 + 북·심벌.

    음악이 끝날 때 다음 마디 첫 박에 이어 튼다(voice/audio.py). 곡의 마디가 모두 다 장조 안이라
    어느 마디 뒤에 붙어도 "끝"으로 들린다. 음 모양·북은 show_music과 같다.
    """
    beat = int(RATE * 60 / MUSIC_BPM)
    buf = [0.0] * (beat + int(RATE * END_HOLD_S))
    rng = random.Random(253)
    chord = (72, 76, 79, 84)  # 도미솔도
    for at, dur, gain in ((0, EIGHTH_S * 0.9, 0.3), (beat, END_HOLD_S, 0.35)):
        for note in chord:
            _add_once(buf, at, tone(midi_hz(note), midi_hz(note), dur), gain)
        _add_once(buf, at, tone(midi_hz(48), midi_hz(48), dur), 0.45)  # 베이스 도
        _add_once(buf, at, _kick(), 0.8)
    _add_once(buf, beat, _noise(0.6, rng), 0.25)  # 심벌처럼 치익
    return _louder(buf)


def _add_once(buf: list[float], start: int, sound: list[float], gain: float) -> None:
    """buf의 start부터 sound를 더한다 (반복하지 않는 소리라 넘치는 끝은 버린다)."""
    for k, v in enumerate(sound[: max(0, len(buf) - start)]):
        buf[start + k] += gain * v


def _louder(samples: list[float]) -> list[float]:
    """크게 들리게: 가장 큰 값을 1로 맞춘 뒤 tanh로 부드럽게 눌러 작은 소리(멜로디·베이스)를 키운다.

    딱 자르면 찢어지는 소리가 나서 둥글게 누른다. 가장 큰 값은 다시 1을 넘지 않는다.
    """
    top = max((abs(x) for x in samples), default=0.0) or 1.0
    k = math.tanh(LOUD_DRIVE)
    return [math.tanh(LOUD_DRIVE * x / top) / k for x in samples]


def to_wav(samples: list[float]) -> bytes:
    """소리 → 16비트 1채널 wav. 가장 큰 값이 PEAK가 되게 맞춘다."""
    top = max((abs(x) for x in samples), default=0.0) or 1.0
    frames = b"".join(struct.pack("<h", int(x / top * PEAK * 32767)) for x in samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return buf.getvalue()


def build(out_dir: Path) -> list[Path]:
    """재롱 음악·마무리 파일을 만든다. 만든 파일 경로를 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, samples in (("music_show", show_music()), ("music_show_end", show_music_end())):
        path = out_dir / f"{name}.wav"
        path.write_bytes(to_wav(samples))
        paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="재롱잔치 음악 만들기 (#252)")
    p.add_argument("--out", type=Path, default=Path("voice/clips"))
    args = p.parse_args(argv)
    for path in build(args.out):
        print(f"만듦: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
