"""audio 테스트: 기기 없이 확인할 수 있는 부분(소리 크기 줄이기, 형식 바꾸기, wav 읽기)만.

실제 녹음 파일 대신 코드 안에서 만든 짧은 숫자 데이터를 쓴다.
"""

import array
import io
import wave

import pytest

from voice.audio import (
    MAX_VOLUME,
    OUTPUT_CHANNELS,
    OUTPUT_RATE,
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


def test_convert_espeak_rate_keeps_duration():
    # espeak-ng 음성은 22050Hz. 0.1초(2205개) -> 48000Hz에서도 0.1초(4800개)
    out = convert_pcm16(pcm(*([1000] * 2205)), 22050, 1)
    assert len(samples(out)) == 4800 * 2
    assert set(samples(out)) == {1000}


def test_convert_empty_input():
    assert convert_pcm16(b"", 22050, 1) == b""
