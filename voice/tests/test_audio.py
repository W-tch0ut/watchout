"""audio 테스트: 기기 없이 확인할 수 있는 부분(소리 크기 줄이기, 형식 바꾸기, wav 읽기,
소리 파일이 없을 때 조용히 있기)만.

실제 녹음 파일 대신 코드 안에서 만든 짧은 숫자 데이터를 쓴다.
"""

import array
import io
import subprocess
import wave

import pytest

from voice.announcer import Phrase
from voice.audio import (
    MAX_VOLUME,
    OUTPUT_CHANNELS,
    OUTPUT_RATE,
    ClipSpeaker,
    clamp_volume,
    clip_choices,
    convert_pcm16,
    read_wav,
    scale_pcm16,
)


def pcm(*samples):
    return array.array("h", samples).tobytes()


def samples(data):
    a = array.array("h")
    a.frombytes(data)
    return list(a)


def test_scale_halves_samples():
    assert samples(scale_pcm16(pcm(1000, -1000, 0), 0.5)) == [500, -500, 0]


def test_volume_is_capped_to_protect_speaker():
    assert clamp_volume(1.0) == MAX_VOLUME
    assert clamp_volume(-1) == 0.0
    out = samples(scale_pcm16(pcm(32767, -32768), 5.0))
    assert out == [int(32767 * MAX_VOLUME), int(-32768 * MAX_VOLUME)]


def make_wav(sampwidth=2, rate=16000, channels=1, frames=b"\x00\x00" * 4):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setsampwidth(sampwidth)
        w.setframerate(rate)
        w.setnchannels(channels)
        w.writeframes(frames)
    return buf.getvalue()


def test_read_wav():
    data, rate, channels = read_wav(make_wav(rate=22050))
    assert (len(data), rate, channels) == (8, 22050, 1)


def test_read_wav_rejects_8bit():
    with pytest.raises(ValueError):
        read_wav(make_wav(sampwidth=1, frames=b"\x80" * 4))


def test_convert_default_is_what_the_amp_accepts():
    # speaker-test로 소리가 난 형식: 48000Hz, 2채널
    assert (OUTPUT_RATE, OUTPUT_CHANNELS) == (48000, 2)


def test_convert_mono_to_stereo_copies_each_sample():
    out = convert_pcm16(pcm(100, -200), 48000, 1)
    assert samples(out) == [100, 100, -200, -200]


def test_convert_stereo_input_is_averaged():
    out = convert_pcm16(pcm(100, 300, -100, -300), 48000, 2)
    assert samples(out) == [200, 200, -200, -200]


def test_convert_upsamples_with_linear_interpolation():
    # 24000Hz -> 48000Hz: 길이는 2배, 사이 값은 이웃 두 점의 중간
    out = convert_pcm16(pcm(0, 1000), 24000, 1, out_channels=1)
    assert samples(out) == [0, 500, 1000, 1000]


def test_convert_22050hz_keeps_duration():
    # 22050Hz 소리 0.1초(2205개) -> 48000Hz에서도 0.1초(4800개)
    out = convert_pcm16(pcm(*([1000] * 2205)), 22050, 1)
    assert len(samples(out)) == 4800 * 2
    assert set(samples(out)) == {1000}


def test_convert_empty_input():
    assert convert_pcm16(b"", 22050, 1) == b""


def make_speaker(clips_dir, logs):
    # 스레드는 큐를 기다리기만 한다. 테스트는 _load/_play를 직접 불러 스피커 없이 확인한다.
    return ClipSpeaker(clips_dir, log=logs.append)


def test_missing_clip_is_silent_and_logs_file_name(tmp_path, monkeypatch):
    # 파일이 없으면 기계 목소리로 읽지 않는다 (#220, 로봇카는 펫 소리만)
    def no_process(*args, **kwargs):
        raise AssertionError("소리 파일이 없을 때 다른 프로그램을 부르면 안 된다")

    monkeypatch.setattr(subprocess, "run", no_process)
    logs = []
    speaker = make_speaker(tmp_path, logs)
    phrase = Phrase("state_arrived", "도착했습니다", urgent=True)
    assert speaker._load(phrase) is None
    speaker._play(phrase)
    assert logs == ["[안내] 도착했습니다 (소리 파일 없음: state_arrived.wav)"]


def test_existing_clip_is_loaded(tmp_path):
    (tmp_path / "cmd_stop.wav").write_bytes(make_wav())
    speaker = make_speaker(tmp_path, [])
    assert speaker._load(Phrase("cmd_stop", "멈출게요", urgent=True)) == make_wav()


def test_app_volume_percent_maps_to_max_volume(tmp_path):
    # 앱 소리 크기 (#254): 100% = MAX_VOLUME(스피커 보호 상한), 50% = 0.4배(지금 차 --volume)
    speaker = make_speaker(tmp_path, [])
    speaker.set_volume_percent(100)
    assert speaker.volume == MAX_VOLUME
    speaker.set_volume_percent(50)
    assert abs(speaker.volume - 0.4) < 1e-9
    speaker.set_volume_percent(0)
    assert speaker.volume == 0.0
    # 범위 밖도 상한을 넘지 않는다
    speaker.set_volume_percent(500)
    assert speaker.volume == MAX_VOLUME
    speaker.set_volume_percent(-20)
    assert speaker.volume == 0.0


def test_clip_choices_finds_numbered_variants_only(tmp_path):
    # 재롱잔치 (#252): state_show_1·_2·_3 중 랜덤. 다른 안내 이름이 앞부분만 같으면 섞지 않는다
    for name in (
        "state_show_1",
        "state_show_2",
        "state_show_x",
        "state_shows",
        "cmd_go",
        "cmd_go_home",
    ):
        (tmp_path / f"{name}.wav").write_bytes(make_wav())
    assert [p.name for p in clip_choices(tmp_path, "state_show")] == [
        "state_show_1.wav",
        "state_show_2.wav",
    ]
    assert [p.name for p in clip_choices(tmp_path, "cmd_go")] == ["cmd_go.wav"]
    assert clip_choices(tmp_path, "state_moving") == []


def test_speaker_picks_one_variant_with_its_rng(tmp_path):
    import random

    (tmp_path / "state_show_1.wav").write_bytes(make_wav(frames=b"\x01\x00" * 4))
    (tmp_path / "state_show_2.wav").write_bytes(make_wav(frames=b"\x02\x00" * 4))

    class Last(random.Random):
        def choice(self, seq):
            return seq[-1]

    speaker = ClipSpeaker(tmp_path, log=lambda _: None, rng=Last())
    wav = speaker._load(Phrase("state_show", "재롱잔치!", urgent=True))
    assert read_wav(wav)[0] == b"\x02\x00" * 4


class FakeOut:
    """가짜 스피커 장치: 받은 소리를 모은다."""

    def __init__(self, sink):
        self.sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, data):
        import time

        self.sink.append(data)
        time.sleep(
            0.005
        )  # 진짜 장치처럼 받는 데 시간이 걸린다 (안 그러면 음악 40초가 순식간에 끝남)


def speaker_with_fake_output(tmp_path, sink, logs=None):
    speaker = ClipSpeaker(tmp_path, log=(logs if logs is not None else []).append)
    speaker._open_output = lambda: FakeOut(sink)
    return speaker


def wait_until(check, timeout=3.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_effect_plays_through_the_mixer(tmp_path):
    (tmp_path / "cmd_stop.wav").write_bytes(make_wav(frames=b"\x10\x00" * 480))
    sink = []
    speaker = speaker_with_fake_output(tmp_path, sink)
    speaker._play(Phrase("cmd_stop", "멈출게요", urgent=True))  # 끝날 때까지 기다린다
    assert sink and any(any(b) for b in sink)
    assert not speaker._mixer.playing("fx")


def test_music_and_effect_play_at_the_same_time(tmp_path):
    from voice import audio

    (tmp_path / "music_show.wav").write_bytes(make_wav(frames=b"\x00\x10" * 4800))
    (tmp_path / "state_show_1.wav").write_bytes(make_wav(frames=b"\x00\x10" * 480))
    sink = []
    speaker = speaker_with_fake_output(tmp_path, sink)
    speaker.music(True)
    assert wait_until(lambda: speaker._mixer.playing("music"))
    speaker._play(Phrase("state_show", "재롱잔치!", urgent=True))
    assert speaker._mixer.playing("music")  # 효과음이 끝나도 음악은 계속
    speaker.music(False)
    assert not speaker._mixer.playing("music")
    # 효과음 + 음악을 더해도 스피커 보호 한계를 넘지 않는다
    limit = int(audio.MAX_VOLUME * 32767)
    import array as _array

    assert max(max(_array.array("h", b"".join(sink))), 0) <= limit


def test_music_without_file_is_silent_and_logs(tmp_path):
    logs = []
    speaker = speaker_with_fake_output(tmp_path, [], logs)
    speaker.music(True)
    assert wait_until(lambda: logs)
    assert logs == ["[안내] 재롱 음악 (소리 파일 없음: music_show.wav)"]
    assert not speaker._mixer.busy


def test_music_turned_off_while_loading_does_not_start(tmp_path):
    (tmp_path / "music_show.wav").write_bytes(make_wav(frames=b"\x00\x10" * 480))
    speaker = speaker_with_fake_output(tmp_path, [])
    speaker._music_on = False  # 불러오는 사이 꺼 달라고 함
    speaker._start_music()
    assert not speaker._mixer.playing("music")


def test_broken_device_drops_sounds_instead_of_hanging(tmp_path):
    (tmp_path / "cmd_stop.wav").write_bytes(make_wav(frames=b"\x10\x00" * 480))
    logs = []
    speaker = ClipSpeaker(tmp_path, log=logs.append)

    def broken():
        raise OSError("장치 없음")

    speaker._open_output = broken
    speaker._play(Phrase("cmd_stop", "멈출게요", urgent=True))  # 멈추지 않고 돌아와야 한다
    assert "[스피커 오류] 장치 없음" in logs


def test_music_plays_at_the_speaker_limit_but_effects_keep_the_volume(tmp_path):
    # 2026-12-15 사용자: 재롱 노래가 작아 잘 안 들림
    # → 음악만 MAX_VOLUME, 삐요요 안내는 --volume 그대로
    from voice import audio

    full = (32767).to_bytes(2, "little", signed=True) * 4800
    (tmp_path / "music_show.wav").write_bytes(make_wav(rate=48000, frames=full))
    (tmp_path / "cmd_stop.wav").write_bytes(make_wav(rate=48000, frames=full))
    sink = []
    speaker = ClipSpeaker(tmp_path, volume=0.4, log=[].append)
    speaker._open_output = lambda: FakeOut(sink)
    music = speaker._music_data()
    speaker._play(Phrase("cmd_stop", "멈출게요", urgent=True))  # 스피커로 나간 소리를 잰다
    import array as _array

    top_music = max(_array.array("h", music))
    top_effect = max(_array.array("h", b"".join(sink)))
    assert top_music == pytest.approx(audio.MAX_VOLUME * 32767, abs=2)  # 보호 한계까지 (넘지 않음)
    assert top_effect == pytest.approx(0.4 * 32767, abs=2)  # 안내 소리는 그대로


def test_app_volume_turns_music_down_only_below_the_default(tmp_path):
    # 앱 기본(50%) 이상이면 재롱 음악은 크게 그대로(2026-12-15 결정), 그 밑은 같은 비율로 작게
    from demo import protocol
    from voice import audio

    assert audio.MUSIC_FULL_AT_PERCENT == protocol.SPEAKER_VOLUME_DEFAULT
    speaker = make_speaker(tmp_path, [])
    assert speaker.music_volume == audio.MUSIC_VOLUME  # 앱이 크기를 보내기 전
    speaker.set_volume_percent(100)
    assert speaker.music_volume == audio.MUSIC_VOLUME
    speaker.set_volume_percent(50)
    assert speaker.music_volume == audio.MUSIC_VOLUME
    speaker.set_volume_percent(25)
    assert speaker.music_volume == pytest.approx(audio.MUSIC_VOLUME / 2)
    speaker.set_volume_percent(0)
    assert speaker.music_volume == 0.0


def test_music_is_rebuilt_when_app_volume_changes(tmp_path):
    full = (32767).to_bytes(2, "little", signed=True) * 4800
    (tmp_path / "music_show.wav").write_bytes(make_wav(rate=48000, frames=full))
    speaker = ClipSpeaker(tmp_path, volume=0.4, log=[].append)
    import array as _array

    loud = max(_array.array("h", speaker._music_data()))
    speaker.set_volume_percent(25)
    quiet = max(_array.array("h", speaker._music_data()))
    assert quiet == pytest.approx(loud / 2, abs=2)
    assert len(speaker._music_cache) == 1  # 지난 크기 음악은 버린다


def test_show_end_finishes_the_bar_and_plays_the_ending(tmp_path):
    # 2026-12-15 사용자: 재롱이 끝나면 음악이 뚝 끊김 → 마디 끝까지 + 마무리 "빠-밤!"
    import threading

    from voice import audio

    bar = round(audio.MUSIC_BAR_S * audio.OUTPUT_RATE)
    music = b"\x00\x10" * (2 * bar)
    (tmp_path / "music_show.wav").write_bytes(make_wav(rate=48000, frames=music))
    (tmp_path / "music_show_end.wav").write_bytes(make_wav(rate=48000, frames=b"\x00\x20" * 480))
    speaker = ClipSpeaker(tmp_path, log=[].append)
    speaker._wake = threading.Event()  # 장치 스레드를 깨우지 않는다: 여기서 직접 read()로 잰다
    speaker._music_on = True
    speaker._start_music()  # 음악과 마무리 소리를 불러 튼다
    mixer = speaker._mixer
    mixer.read(bar // 2)  # 마디 한가운데
    speaker.music(False, ending=True)
    assert mixer.playing("music")  # 바로 끊지 않는다
    tail = audio.convert_pcm16(audio.scale_pcm16(b"\x00\x20" * 480, audio.MUSIC_VOLUME), 48000, 1)
    out = mixer.read(bar - bar // 2 + 480)  # 마디 끝까지 + 마무리
    assert out[-len(tail) :] == tail  # 마디 끝 바로 뒤에 마무리 소리
    assert not mixer.playing("music")


def test_stop_command_cuts_the_music_right_away(tmp_path):
    (tmp_path / "music_show.wav").write_bytes(make_wav(rate=48000, frames=b"\x00\x10" * 4800))
    speaker = speaker_with_fake_output(tmp_path, [])
    speaker.music(True)
    assert wait_until(lambda: speaker._mixer.playing("music"))
    speaker.music(False)  # 멈춤·🔇: ending 없이
    assert not speaker._mixer.playing("music")
