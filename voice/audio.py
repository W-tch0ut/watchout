"""스피커를 직접 다루는 부분 (기기가 있어야 소리가 난다).

ClipSpeaker: 미리 넣어 둔 펫 소리 파일(<id>.wav)을 튼다. 파일이 없으면 소리 없이 로그만 남긴다.
같은 안내에 소리가 여러 개면(<id>_1.wav, <id>_2.wav …) 틀 때마다 하나를 랜덤으로 고른다
(#252 재롱잔치). 재롱 음악(music_show.wav)은 다른 안내 소리와 겹쳐도 같이 난다(재롱 중 멈춤
대답 등): 스피커 장치는 한 번에 한 소리만 열 수 있어서 voice/mixer.py로 섞어 장치 하나로 보낸다
(안내 소리는 지금처럼 하나씩 차례로).
문장을 기계 목소리로 읽지 않는다: 로봇카는 말하지 않고 펫 소리만 낸다(팀 결정, #220).

sounddevice는 소리를 낼 때만 필요하므로 함수 안에서 import 한다. 그래서 스피커가 없어도
소리 크기 계산 같은 로직 테스트는 돌아간다.
"""

from __future__ import annotations

import array
import io
import queue
import random
import sys
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

from voice.announcer import Phrase
from voice.mixer import Mixer

# 스피커 보호: 0.5W 스피커에 MAX98357A(8Ω, GAIN→Vin 6dB 연결 시 최대 약 0.7W)를 쓴다.
# 소리 크기를 0.8배로 묶으면 출력은 0.8² ≈ 0.64배 → 약 0.45W로 스피커 정격 안에 들어온다.
MAX_VOLUME = 0.8
_INT16_MIN, _INT16_MAX = -32768, 32767

# MAX98357A(I2S)는 장치를 직접 열면 정해진 형식만 받는다. 펫 소리 원본(44100Hz)이나 22050Hz·1채널
# 소리를 그대로 보내면 "Invalid sample rate"로 거절되므로, speaker-test로 소리가 난 형식에 맞춘다.
OUTPUT_RATE = 48000
OUTPUT_CHANNELS = 2

# 재롱 음악 (#252). 끝 신호(show가 아닌 상태)를 놓쳐도 MUSIC_MAX_S 뒤 멈춘다
# (재롱 한 번은 30초 안쪽).
# 음악은 안내 소리 크기(--volume, 차는 0.4)와 상관없이 스피커 보호 한계(MAX_VOLUME)로 튼다:
# 0.4로는 노래가 작아 잘 안 들렸다 (2026-12-15 실물 본 사용자). 삐요요 안내 소리는 그대로
MUSIC_ID = "music_show"
MUSIC_VOLUME = MAX_VOLUME
# 앱 소리 크기(#254)가 이 %(앱 기본값, demo/protocol.py SPEAKER_VOLUME_DEFAULT) 이상이면 음악은
# MUSIC_VOLUME 그대로, 그보다 작으면 같은 비율로 줄인다. 기본값에서는 위 결정(음악은 크게) 그대로다
MUSIC_FULL_AT_PERCENT = 50
# 재롱이 끝나면 음악을 뚝 끊지 않고 다음 마디 첫 박까지 튼 뒤 마무리("빠-밤!")를 붙인다
# (2026-12-15 사용자). 한 마디는 4박 = 1.6초 (150BPM, voice/make_show_clips.py와 같음).
# 멈춤 명령·🔇은 지금처럼 바로 끈다
MUSIC_END_ID = "music_show_end"
MUSIC_BAR_S = 4 * 60 / 150
MUSIC_MAX_S = 40.0
BLOCK_FRAMES = 1024  # 한 번에 장치로 보내는 양 (약 21ms)
IDLE_CLOSE_S = 0.5  # 소리가 없으면 이만큼 뒤 장치를 닫는다


def clamp_volume(volume: float) -> float:
    return max(0.0, min(volume, MAX_VOLUME))


def _clip16(value: float) -> int:
    return max(_INT16_MIN, min(_INT16_MAX, int(round(value))))


def _to_samples(data: bytes) -> array.array:
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder == "big":  # wav는 little-endian
        samples.byteswap()
    return samples


def _to_bytes(samples: array.array) -> bytes:
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


def scale_pcm16(data: bytes, volume: float) -> bytes:
    """16비트 소리 데이터의 크기를 volume배로 줄인다 (MAX_VOLUME을 넘지 않음)."""
    v = clamp_volume(volume)
    samples = _to_samples(data)
    for i, s in enumerate(samples):
        samples[i] = max(_INT16_MIN, min(_INT16_MAX, int(s * v)))
    return _to_bytes(samples)


def convert_pcm16(
    data: bytes,
    rate: int,
    channels: int,
    out_rate: int = OUTPUT_RATE,
    out_channels: int = OUTPUT_CHANNELS,
) -> bytes:
    """16비트 소리를 앰프가 받는 형식(기본 48000Hz, 2채널)으로 바꾼다.

    채널은 평균을 내 하나로 합친 뒤 out_channels개로 똑같이 복사하고(안내 음성은 한 목소리라
    좌우가 같아도 된다), 샘플레이트는 이웃한 두 점 사이를 직선으로 이어서(선형 보간) 바꾼다.
    """
    samples = _to_samples(data)
    frames = len(samples) // channels
    if frames == 0:
        return b""
    mono = [sum(samples[i * channels : (i + 1) * channels]) / channels for i in range(frames)]
    out_frames = max(1, round(frames * out_rate / rate))
    step = rate / out_rate
    out = array.array("h")
    for j in range(out_frames):
        pos = j * step
        i = min(int(pos), frames - 1)
        frac = pos - i
        nxt = mono[i + 1] if i + 1 < frames else mono[i]
        value = _clip16(mono[i] + (nxt - mono[i]) * frac)
        out.extend([value] * out_channels)
    return _to_bytes(out)


def read_wav(data: bytes) -> tuple[bytes, int, int]:
    """wav 파일 내용 → (소리 데이터, 샘플레이트, 채널 수). 16비트 wav만 받는다."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("16비트 wav만 지원한다")
        return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels()


def clip_choices(clips_dir: Path, clip_id: str) -> list[Path]:
    """이 안내에 틀 수 있는 소리 파일들: <id>.wav와 <id>_<번호>.wav. 이름 순서로 돌려준다.

    번호만 받는다: state_show_1.wav는 state_show의 소리지만,
    cmd_go_home.wav는 cmd_go의 소리가 아니다.
    """
    found = []
    for path in clips_dir.glob(f"{clip_id}*.wav"):
        rest = path.stem[len(clip_id) :]
        if rest == "" or (rest.startswith("_") and rest[1:].isdigit()):
            found.append(path)
    return sorted(found)


class ClipSpeaker:
    """문장 id로 음성 파일을 찾아 틀어 준다.

    따로 도는 스레드에서 틀어서, 말하는 동안에도 로봇카 프로그램이 멈추지 않는다.
    """

    def __init__(
        self,
        clips_dir: Path,
        volume: float = 0.6,
        device: str | int | None = None,
        log: Callable[[str], None] = print,
        rng: random.Random | None = None,
    ) -> None:
        self._clips_dir = clips_dir
        self._rng = rng or random.Random()
        self._volume = clamp_volume(volume)
        self._music_volume = MUSIC_VOLUME  # 앱 소리 크기로 바뀜 (#254)
        self._device = device
        self._log = log
        self._queue: queue.Queue[Phrase] = queue.Queue()
        self._playing = threading.Event()
        # 효과음 + 음악을 더해도 스피커 보호 MAX_VOLUME을 넘지 않게 자른다
        self._mixer = Mixer(OUTPUT_CHANNELS, limit=int(MAX_VOLUME * _INT16_MAX))
        self._wake = threading.Event()
        self._music_on = False  # 음악을 원하는가 (불러오는 사이 꺼 달라고 하면 틀지 않는다)
        self._music_cache: dict[
            tuple[Path, float], bytes
        ] = {}  # 바꾼 음악 (차에서 바꾸기에 몇 초 걸림)
        self._music_end: bytes | None = None  # 마무리 소리 (음악을 켤 때 불러 둠)
        self._music_ending = False  # 음악이 마무리 중인가 (마디 끝까지 + 마무리 소리)
        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._output, daemon=True).start()

    def set_volume_percent(self, percent: float) -> None:
        """앱 소리 크기 (#254). 다음에 트는 소리부터 바뀐다 (지금 나오는 음악은 다음 재롱부터).

        - 안내 소리: MAX_VOLUME의 percent% (0~100). 50% = 0.4배로 지금 차 --volume과 같다
        - 재롱 음악: percent가 MUSIC_FULL_AT_PERCENT 이상이면 MUSIC_VOLUME,
          그보다 작으면 같은 비율로 줄인다

        float 하나씩 바꾸는 것이라 소리 트는 스레드와 따로 잠그지 않는다.
        """
        p = max(0.0, min(100.0, percent))
        self._volume = clamp_volume(MAX_VOLUME * p / 100.0)
        self._music_volume = clamp_volume(MUSIC_VOLUME * min(1.0, p / MUSIC_FULL_AT_PERCENT))

    @property
    def volume(self) -> float:
        """지금 안내 소리 크기 (0~MAX_VOLUME배)"""
        return self._volume

    @property
    def music_volume(self) -> float:
        """지금 재롱 음악 크기 (0~MAX_VOLUME배)"""
        return self._music_volume

    @property
    def busy(self) -> bool:
        return self._playing.is_set() or not self._queue.empty()

    def say(self, phrase: Phrase) -> None:
        if phrase.urgent:  # 급한 안내는 기다리던 안내를 건너뛰고 먼저
            while not self._queue.empty():
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
        self._playing.set()  # 큐에 넣는 순간부터 busy
        self._queue.put(phrase)

    def _worker(self) -> None:
        while True:
            phrase = self._queue.get()
            self._playing.set()
            try:
                self._play(phrase)
            except Exception as e:  # 스피커 문제로 음성 기능 전체가 멈추면 안 된다
                self._log(f"[스피커 오류] {e}")
            finally:
                if self._queue.empty():
                    self._playing.clear()

    def music(self, on: bool, *, ending: bool = False) -> None:
        """재롱 음악 켜기·끄기. 켜기는 다른 스레드에서 불러와 MQTT 받는 쪽을 막지 않는다.

        ending=True로 끄면 다음 마디 첫 박까지 틀고 마무리 소리로 끝낸다(재롱이 끝났을 때).
        False면 바로 끈다(멈춤 명령·🔇).
        """
        self._music_on = on
        if not on:
            if ending:
                # 마무리 소리는 음악을 켤 때 미리 불러 둔다 (여기는 MQTT 받는 쪽이라 막지 않게)
                bar = round(MUSIC_BAR_S * OUTPUT_RATE)
                self._mixer.finish("music", bar, self._music_end or b"")
                self._music_ending = True
            else:
                self._mixer.stop("music")
                self._music_ending = False
        elif self._music_ending or not self._mixer.playing("music"):
            # 마무리 중에 새 재롱이 시작되면 마무리를 버리고 음악을 처음부터
            threading.Thread(target=self._start_music, daemon=True).start()

    def _start_music(self) -> None:
        try:
            data = self._music_data()
        except Exception as e:  # 음악 파일이 깨져도 효과음은 계속
            self._log(f"[스피커 오류] 음악: {e}")
            return
        if data is None:
            self._log(f"[안내] 재롱 음악 (소리 파일 없음: {MUSIC_ID}.wav)")
            return
        # 마무리 소리도 지금 소리 크기로 (크기별로 캐시돼 있어 다시 바꾸지 않으면 빠름)
        self._music_end = self._music_end_data()
        if self._music_on and (self._music_ending or not self._mixer.playing("music")):
            self._music_ending = False
            until = int(MUSIC_MAX_S * OUTPUT_RATE)
            self._mixer.play("music", data, loop=True, until_frames=until)
            self._wake.set()

    def _music_end_data(self) -> bytes | None:
        """마무리 소리 (없거나 깨졌으면 None: 그러면 마디 첫 박에서 조용히 끝난다)."""
        try:
            return self._music_data(MUSIC_END_ID)
        except Exception as e:
            self._log(f"[스피커 오류] 음악 마무리: {e}")
            return None

    def _music_data(self, clip_id: str = MUSIC_ID) -> bytes | None:
        choices = clip_choices(self._clips_dir, clip_id)
        if not choices:
            return None
        path = self._rng.choice(choices)
        volume = self._music_volume
        key = (path, volume)  # 크기가 바뀌면 다시 만든다 (앱 막대, #254)
        if key not in self._music_cache:
            pcm, rate, channels = read_wav(path.read_bytes())
            music = scale_pcm16(pcm, volume)
            self._music_cache = {k: v for k, v in self._music_cache.items() if k[0] != path}
            self._music_cache[key] = convert_pcm16(music, rate, channels)
        return self._music_cache[key]

    def _load(self, phrase: Phrase) -> bytes | None:
        """펫 소리 파일 내용. 없으면 None (문장을 기계 목소리로 대신 읽지 않는다)."""
        choices = clip_choices(self._clips_dir, phrase.id)
        if not choices:
            return None
        return self._rng.choice(choices).read_bytes()

    def _play(self, phrase: Phrase) -> None:
        wav = self._load(phrase)
        if wav is None:
            # 파일 이름을 남겨 두면 차에 어떤 펫 소리 파일이 빠졌는지 바로 안다
            self._log(f"[안내] {phrase.text} (소리 파일 없음: {phrase.id}.wav)")
            return
        self._log(f"[안내] {phrase.text}")
        pcm, rate, channels = read_wav(wav)
        data = convert_pcm16(scale_pcm16(pcm, self._volume), rate, channels)
        self._mixer.play("fx", data)
        self._wake.set()
        while self._mixer.playing("fx"):  # 효과음은 하나씩 차례로 (끝날 때까지 기다린다)
            time.sleep(0.02)

    def _open_output(self):
        """스피커 장치 열기. 테스트는 이것을 가짜로 바꾼다."""
        import sounddevice as sd

        return sd.RawOutputStream(
            samplerate=OUTPUT_RATE, channels=OUTPUT_CHANNELS, dtype="int16", device=self._device
        )

    def _output(self) -> None:
        """섞인 소리를 장치로 보낸다. 소리가 있을 때만 장치를 열고, 조용해지면 닫는다."""
        while True:
            self._wake.wait()
            self._wake.clear()
            if not self._mixer.busy:
                continue
            try:
                with self._open_output() as out:
                    quiet_since: float | None = None
                    while True:
                        if self._mixer.busy:
                            quiet_since = None
                        elif quiet_since is None:
                            quiet_since = time.monotonic()
                        elif time.monotonic() - quiet_since > IDLE_CLOSE_S:
                            break
                        out.write(self._mixer.read(BLOCK_FRAMES))  # 장치가 받을 때까지 기다림
            except Exception as e:  # 스피커 문제로 음성 기능 전체가 멈추면 안 된다
                self._log(f"[스피커 오류] {e}")
                self._mixer.clear()  # 못 트는 소리를 쥐고 있으면 효과음 차례가 끝나지 않는다
