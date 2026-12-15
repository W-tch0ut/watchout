"""재롱 음악 만들기 테스트 (#252)."""

import io
import wave

import pytest

from voice.audio import MUSIC_END_ID, MUSIC_ID, clip_choices, read_wav
from voice.make_show_clips import MUSIC_BPM, PEAK, RATE, build, show_music, show_music_end, to_wav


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


def test_build_makes_only_the_music_and_its_ending(tmp_path):
    # 2026-12-11 사용자 결정: 재롱 효과음은 빼고 음악만. 2026-12-15: 뚝 끊기지 않게 마무리 소리
    names = [p.name for p in build(tmp_path)]
    assert names == ["music_show.wav", "music_show_end.wav"]
    # 마무리는 음악 반복 후보(music_show_<번호>)에 섞이지 않는다
    assert [p.name for p in clip_choices(tmp_path, MUSIC_ID)] == ["music_show.wav"]
    assert [p.name for p in clip_choices(tmp_path, MUSIC_END_ID)] == ["music_show_end.wav"]


def test_music_ending_is_short_and_safe():
    end = show_music_end()
    beat_s = 60 / MUSIC_BPM
    assert beat_s < len(end) / RATE <= 2.0  # 빠(첫 박) - 밤(한 박 뒤, 길게)
    assert max(abs(x) for x in end) <= 1.0
    assert abs(end[-1]) < 0.05  # 끝은 거의 조용히 사라짐 (뚝 끊기지 않게)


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


def test_song_loop_is_whole_bars_so_the_ending_lands_on_a_downbeat():
    # 음악을 끝낼 때 "다음 마디 첫 박"을 곡 처음부터 세므로 반복 한 바퀴가 마디의 배수여야 한다
    from voice import audio

    bar = round(audio.MUSIC_BAR_S * RATE)
    assert len(show_music()) % bar == 0
    assert audio.MUSIC_BAR_S == 4 * 60 / MUSIC_BPM  # 한 마디 = 4박 (같은 빠르기)
