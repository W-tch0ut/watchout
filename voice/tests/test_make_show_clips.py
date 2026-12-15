"""재롱 음악 만들기 테스트 (#252)."""

import io
import wave

import pytest

from voice.audio import MUSIC_ID, clip_choices, read_wav
from voice.make_show_clips import PEAK, RATE, build, show_music, to_wav


def wav_info(data: bytes):
    with wave.open(io.BytesIO(data)) as w:
        return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()


def test_music_is_16bit_mono_and_capped_for_the_speaker():
    rate, channels, width, frames = wav_info(to_wav(show_music()))
    assert (rate, channels, width) == (RATE, 1, 2)
    pcm, _, _ = read_wav(to_wav(show_music()))
    peak = max(
        abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) for i in range(0, len(pcm), 2)
    )
    assert peak <= int(PEAK * 32767) and PEAK < 1.0  # 꽉 차서 찢어지지 않게


def test_music_is_mastered_loud():
    # 2026-12-15 사용자: 노래가 작음 → 북소리만 크고 멜로디가 작지 않게 눌러서 평균 크기를 키운다
    import math

    s = show_music()
    rms = math.sqrt(sum(x * x for x in s) / len(s))
    assert max(abs(x) for x in s) <= 1.0
    assert rms >= 0.3  # 예전(눌러 키우기 전) 약 0.15


def test_build_makes_only_the_music(tmp_path):
    # 2026-12-11 사용자 결정: 재롱 효과음은 빼고 음악만
    names = [p.name for p in build(tmp_path)]
    assert names == ["music_show.wav"]
    assert [p.name for p in clip_choices(tmp_path, MUSIC_ID)] == ["music_show.wav"]


def test_show_music_is_one_loop_at_the_dance_tempo():
    from car import show
    from voice import make_show_clips as m

    assert m.MUSIC_BPM == show.SHOW_BPM  # 춤과 음악의 박자가 같다
    music = m.show_music()
    assert len(music) / m.RATE == pytest.approx(8 * 4 * 60 / m.MUSIC_BPM, abs=0.01)  # 12.8초
    assert max(abs(x) for x in music) > 0.1


def test_show_music_is_the_same_every_build():
    from voice import make_show_clips as m

    a = m.show_music()
    assert a[:2000] == m.show_music()[:2000]


def test_song_has_eight_notes_per_bar():
    from voice import make_show_clips as m

    assert len(m.SONG) == m.MUSIC_BARS
    assert all(len(melody) == 8 for _, melody in m.SONG)
