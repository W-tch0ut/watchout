"""명령·로봇카 상태 → 스피커로 말할 문장.

두 가지를 안내한다.
1. 명령을 받았을 때의 짧은 대답. 예) {"cmd": "approach"} → "갈게요"
   워치 제스처로 온 명령이든 워치 음성으로 온 명령이든 똑같이 대답한다.
2. 로봇카 상태가 바뀌었을 때. 예) "moving" → "움직이는 중입니다"
   같은 상태가 계속 들어와도 한 번만 말하고, 너무 자주 말하지 않게 간격을 둔다.

멈춤·응급·도착처럼 중요한 안내(urgent)는 간격과 상관없이 바로 말한다.
문장마다 짧은 id가 있다. 스피커는 id로 미리 넣어 둔 펫 소리 파일(<id>.wav)을 찾아 튼다.
문장은 소리로 말하지 않고 화면·로그와 파일 이름표로만 쓴다(팀 결정, docs/car-voice.md).

목록은 차가 실제로 보내는 것만 둔다(#220). 상태는 차 노드가 보내는 idle·moving·arrived·
stopped·checking(CLAUDE.md "명령 메시지 형식"), 명령은 #34 명령 목록이다.
조이스틱은 움직일 때도 멈출 때도 소리를 내지 않는다(2026-12-10 사용자 결정): drive는 손을 대고
있는 동안 0.15초마다 오고(넣으면 1초에 7번 울림), 손을 떼면 stop이 온다. 그래서 마지막 drive 뒤
JOYSTICK_QUIET_S 동안 온 stop과 상태(움직임·멈춤·막힘)는 조용히 넘긴다. 낙상 확인(checking)은 예외.
소리를 끄면(mute, 앱 🔇 버튼 #speaker) 아무 소리도 내지 않는다.
재롱잔치(#252)는 효과음 없이 재롱 음악만 낸다(2026-12-11 사용자 결정): 첫 show에 켜고,
show가 아닌 상태(끝·멈춤)나 멈춤 명령·소리 끄기에서 끈다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Phrase:
    id: str  # 음성 파일 이름 (<id>.wav)
    text: str  # 화면·로그에 보이는 문장 (스피커는 이 문장을 말하지 않고 펫 소리를 낸다)
    urgent: bool = False  # True면 간격·중복 검사 없이 바로 말한다 (멈춤·응급·도착 같은 결과)


# 마지막 조이스틱 drive 뒤 이 시간 안의 stop·상태는 조이스틱 것으로 보고 소리를 내지 않는다.
# drive는 0.15초마다 오므로 손을 떼고 상태 답이 올 때까지 넉넉히 잡는다.
JOYSTICK_QUIET_S = 2.0
# 명령 대답("갈게요") 뒤 이 시간 안에 온 출발(moving)은 소리 없이 넘긴다. 대답이 이미 출발을
# 알렸고, 둘이 붙어 나면 길게 "삐비비삑!삑"처럼 들렸다(2026-12-10 사용자 결정, 이리 와는 짧게).
REPLY_COVERS_MOVING_S = 2.0
# 조이스틱 중에도 소리를 내는 상태 (안전: 낙상 확인)
ALWAYS_SAY_STATES = frozenset({"checking"})

# 로봇카 상태 → 안내 문장. 차 노드가 보내는 상태만 둔다(#220). idle은 소리 없이 기억만 한다.
STATE_PHRASES: dict[str, Phrase] = {
    "moving": Phrase("state_moving", "움직이는 중입니다"),
    # 도착·막힘은 일의 결과라서 출발 소리 바로 뒤(3초 안)에 와도 빠뜨리지 않는다.
    "arrived": Phrase("state_arrived", "도착했습니다", urgent=True),
    "stopped": Phrase("state_stopped", "멈췄습니다", urgent=True),
    "checking": Phrase("state_checking", "괜찮으세요? 상태를 확인하고 있어요", urgent=True),
}

# 명령 이름(cmd) → 받았다는 대답. 명령 형식은 #34 기준. drive(조이스틱)는 일부러 뺀다(위 설명).
COMMAND_PHRASES: dict[str, Phrase] = {
    "stop": Phrase("cmd_stop", "멈출게요", urgent=True),
    "approach": Phrase("cmd_approach", "갈게요"),
    "follow": Phrase("cmd_follow", "따라갈게요"),
    "turn": Phrase("cmd_turn", "돌게요"),
    "move": Phrase("cmd_move", "움직일게요"),
    "strafe": Phrase("cmd_strafe", "비킬게요"),
    "grab": Phrase("cmd_grab", "가져올게요"),
    "go_home": Phrase("cmd_go_home", "집에 갈게요"),
}


def all_phrases() -> list[Phrase]:
    return [*STATE_PHRASES.values(), *COMMAND_PHRASES.values()]


class Speaker(Protocol):
    """스피커. 실제 기기는 audio.ClipSpeaker, 테스트는 가짜를 쓴다."""

    def say(self, phrase: Phrase) -> None: ...

    def music(self, on: bool, *, ending: bool = False) -> None:
        """재롱 음악 켜기·끄기 (효과음과 같이 난다). ending=True면 박자에 맞춰 마무리하며 끈다."""


class Announcer:
    """명령을 받거나 상태가 바뀌면 안내 문장을 말한다."""

    def __init__(
        self,
        speaker: Speaker,
        clock: Callable[[], float],
        min_interval_s: float = 3.0,
    ) -> None:
        self._speaker = speaker
        self._clock = clock
        self._min_interval_s = min_interval_s
        self._last_state: str | None = None
        self._last_time: float | None = None
        self._joystick_at: float | None = None  # 마지막 조이스틱 drive (또는 그 뒤 stop) 시각
        self._reply_at: float | None = None  # 마지막 명령 대답 소리 시각 (stop 제외)
        self._muted = False  # 앱에서 소리 끄기 (#speaker)
        self._music = False  # 재롱 음악이 켜져 있는가

    @property
    def muted(self) -> bool:
        return self._muted

    @muted.setter
    def muted(self, value: bool) -> None:
        self._muted = value
        if value:
            self._set_music(False)

    def _set_music(self, on: bool, *, ending: bool = False) -> None:
        if on != self._music:
            self._music = on
            if on:
                self._speaker.music(True)
            else:
                self._speaker.music(False, ending=ending)

    def set_volume_percent(self, percent: int) -> None:
        """앱 소리 크기 (#254): 차가 낼 수 있는 가장 큰 소리의 percent%.

        스피커가 크기를 못 바꾸면(테스트 가짜 등) 무시한다.
        """
        setter = getattr(self._speaker, "set_volume_percent", None)
        if setter is not None:
            setter(percent)

    def _joystick_quiet(self) -> bool:
        if self._joystick_at is None:
            return False
        return self._clock() - self._joystick_at <= JOYSTICK_QUIET_S

    def on_command(self, command: Mapping[str, object]) -> Phrase | None:
        """명령을 받았다는 대답. 사람이 방금 시킨 일이라 간격 검사 없이 바로 말한다.

        대답은 상태 안내의 간격 계산에 넣지 않는다. 다만 대답 바로 뒤(REPLY_COVERS_MOVING_S)의
        출발(moving)은 대답이 대신하므로 소리 없이 넘긴다. 도착·막힘·낙상 확인은 그대로 낸다.
        """
        name = str(command.get("cmd"))
        if name == "stop":
            self._set_music(False)  # 재롱 중 멈춤: 차가 끝 상태를 보내기 전에 음악부터 끈다
        if name == "drive":
            self._joystick_at = self._clock()  # 조이스틱: 소리 없이 시각만 적는다
            return None
        if name == "stop" and self._joystick_quiet():
            self._joystick_at = self._clock()  # 손을 뗀 stop. 뒤따르는 상태 답도 조용히
            return None
        if name != "stop":
            self._joystick_at = None  # 다른 명령(이리 와 등)은 조이스틱이 끝난 것
        phrase = COMMAND_PHRASES.get(name)
        if phrase is None:
            return None  # 모르는 명령은 대답하지 않는다
        if self.muted:
            return None
        self._reply_at = None if name == "stop" else self._clock()
        self._speaker.say(phrase)
        return phrase

    def _reply_covers(self, state: str) -> bool:
        """방금 낸 명령 대답이 이 출발 소리를 대신하는가."""
        if state != "moving" or self._reply_at is None:
            return False
        return self._clock() - self._reply_at <= REPLY_COVERS_MOVING_S

    def on_state(self, state: str) -> Phrase | None:
        """로봇카 상태를 받는다. 말한 문장을, 말하지 않았으면 None을 돌려준다."""
        # 재롱이 끝난 상태(show가 아님)면 음악을 박자에 맞춰 마무리한다 (멈춤·🔇은 바로 끔)
        self._set_music(state == "show" and not self.muted, ending=True)
        phrase = STATE_PHRASES.get(state)
        if phrase is None:
            # 안내할 필요 없는 상태 (예: idle). 소리는 내지 않지만 상태가 바뀐 것은 기억한다.
            # 실제 차는 moving → idle → moving 으로 보내므로, 기억하지 않으면 두 번째 출발이 묻힌다.
            self._last_state = state
            return None
        now = self._clock()
        if state not in ALWAYS_SAY_STATES and self._joystick_quiet():
            self._last_state = state  # 조이스틱으로 움직이고 선 것: 소리 없이 기억만
            return None
        if self.muted:
            self._last_state = state
            return None
        if self._reply_covers(state):
            self._reply_at = None  # 한 번만 대신한다
            self._last_state = state
            self._last_time = now  # 대답 바로 뒤 다른 상태 안내도 3초 간격을 지킨다
            return None
        if not phrase.urgent:
            if state == self._last_state:
                return None  # 같은 상태를 또 말하지 않는다
            if self._last_time is not None and now - self._last_time < self._min_interval_s:
                return None  # 너무 자주 말하지 않는다
        self._last_state = state
        self._last_time = now
        self._speaker.say(phrase)
        return phrase
