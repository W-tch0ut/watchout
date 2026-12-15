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
    # 앱 소리 크기 (#254): 100% = MAX_VOLUME(스피커 보호 상한), 75% = 0.6배(예전 기본값)
    speaker = make_speaker(tmp_path, [])
    speaker.set_volume_percent(100)
    assert speaker.volume == MAX_VOLUME
    speaker.set_volume_percent(75)
    assert abs(speaker.volume - 0.6) < 1e-9
    speaker.set_volume_percent(0)
    assert speaker.volume == 0.0
    # 범위 밖도 상한을 넘지 않는다
    speaker.set_volume_percent(500)
    assert speaker.volume == MAX_VOLUME
    speaker.set_volume_percent(-20)
    assert speaker.volume == 0.0
