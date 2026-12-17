"""폰과의 연결이 끊겼는지 본다 → 차가 스스로 멈춘다 (2026-12-10 사용자 결정).

MQTT 우체국(mosquitto)이 차 안에 있어서, 폰과 와이파이가 끊겨도 차 노드의 MQTT 연결은
멀쩡하다. 그래서 "통신이 끊기면 스스로 멈춘다"(CLAUDE.md)가 폰이 끊긴 경우엔 걸리지 않았다.

폰은 1초마다 자기한테 확인 편지(`watchout/cars/{id}/ping/{폰}`, #126)를 보낸다
(편지에 `every_ms`로 간격을 적는다. 예전 폰 앱은 5초마다, `every_ms` 없음). 이 편지도 차 안
우체국을 지나가니, 차가 같이 들으면 폰이 아직 붙어 있는지 알 수 있다.
- 폰 편지(또는 폰 명령)를 한 번이라도 받은 뒤, 그 편지 간격으로 정한 시간 동안 아무것도 안 오면
  "끊김": 1초 편지는 8초(와이파이가 잠깐 흔들려도 서지 않게, 2026-12-16 사용자 결정 #298.
  전에는 3초), 간격을 모르는 예전 폰(5초)은 12초
  (한 번도 안 받았으면 판단하지 않는다: 시험 도구로 직접 움직일 때 방해하지 않게)
- 차 와이파이(wlan0)가 내려가면 바로 "끊김"
끊김이 되는 그 순간 한 번만 알린다. 무엇을 멈출지는 차 노드가 정한다.
끊긴 채 10초가 지나면 집으로 간다 (LinkHomeTimer, 2026-12-15 사용자 결정).

모터·네트워크에 직접 접근하지 않는다 (시각과 값만 받는다). 그래서 차 없이 테스트한다.
"""

from __future__ import annotations

from pathlib import Path

# 간격을 모르는 편지(예전 폰 앱, 5초마다): 두 통 빠져도 기다리고 세 번째에 끊김 (10초 + 여유 2초)
DEFAULT_TIMEOUT_S = 12.0
# 간격을 아는 편지: 간격의 이만큼 (아주 느린 편지만 이 값으로 정해진다)
MISSED_LETTERS = 3
# 아무리 짧아도 이보다는 기다린다 (와이파이가 잠깐 흔들려도 괜히 서지 않게).
# 1초 편지 → 8초 (편지 일곱 통 빠짐까지 봐줌). 5~10초 사이로
# (2026-12-16 사용자 결정 #298, 전에는 3초)
MIN_TIMEOUT_S = 8.0
WIFI_STATE_FILE = Path("/sys/class/net/wlan0/operstate")
# 끊긴 채 이만큼 지나면 집으로 간다 (그 전에 다시 붙으면 가지 않음)
HOME_AFTER_LOST_S = 10.0


class LinkGuard:
    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be > 0")
        self._timeout_s = timeout_s
        self._deadline: float | None = None  # 이때까지 다음 편지가 와야 한다
        self._wifi_up = True
        self._lost = False

    @property
    def lost(self) -> bool:
        return self._lost

    def on_alive(self, now: float, every_s: float | None = None) -> None:
        """폰 확인 편지나 폰 명령을 받았다. every_s: 편지에 적힌 간격(모르면 None → timeout_s).

        폰이 여럿이면 가장 늦게까지 기다리는 것을 따른다 (한 폰이라도 붙어 있으면 끊김 아님).
        """
        wait = self.wait_for(every_s)
        if self._deadline is None or now + wait > self._deadline:
            self._deadline = now + wait

    def wait_for(self, every_s: float | None) -> float:
        if every_s is None or every_s <= 0:
            return self._timeout_s
        return max(MIN_TIMEOUT_S, every_s * MISSED_LETTERS)

    def on_wifi(self, up: bool | None) -> None:
        """차 와이파이 상태. 모르면(None) 바꾸지 않는다."""
        if up is not None:
            self._wifi_up = up

    def check(self, now: float) -> str | None:
        """끊김이 **새로** 생겼으면 까닭("wifi"·"phone"), 다시 이어졌으면 "back", 그 밖엔 None."""
        reason = self._reason(now)
        if reason is not None and not self._lost:
            self._lost = True
            return reason
        if reason is None and self._lost:
            self._lost = False
            return "back"
        return None

    def _reason(self, now: float) -> str | None:
        if not self._wifi_up:
            return "wifi"
        if self._deadline is not None and now > self._deadline:
            return "phone"
        return None


class LinkHomeTimer:
    """끊긴 채 HOME_AFTER_LOST_S가 지나면 집으로 가라고 알린다 (2026-12-15 사용자 결정).

    끊기면 먼저 선다 (LinkGuard). 잠깐 흔들렸다 바로 붙는 일이 많아 곧장 집에 가면 하던 일이
    자주 끊긴다. 그래서 정한 시간 동안 다시 안 붙을 때만 간다. 다시 붙으면 잊는다.
    언제 갈 수 있는지(낙상 확인 중이 아닌지 등)는 차 노드가 정하고, 가거나 포기하면 clear()한다.
    """

    def __init__(self, delay_s: float = HOME_AFTER_LOST_S) -> None:
        if delay_s <= 0:
            raise ValueError("delay_s must be > 0")
        self._delay_s = delay_s
        self._lost_at: float | None = None

    @property
    def pending(self) -> bool:
        return self._lost_at is not None

    def on_lost(self, now: float) -> None:
        self._lost_at = now

    def clear(self) -> None:
        """다시 이어졌거나, 집으로 출발했거나, 가지 않기로 했다."""
        self._lost_at = None

    def due(self, now: float) -> bool:
        """끊긴 지 delay_s가 지났나. clear()할 때까지 계속 True (지금 못 가면 다음에 다시 본다)."""
        return self._lost_at is not None and now - self._lost_at >= self._delay_s


def read_wifi_up(path: Path = WIFI_STATE_FILE) -> bool | None:
    """wlan0이 켜져 있나. 파일이 없으면(PC·유선) None."""
    try:
        state = path.read_text(encoding="ascii").strip()
    except OSError:
        return None
    return state != "down"


def lost_message(reason: str) -> str:
    """폰에 남길 말 (다시 연결되면 보인다)."""
    if reason == "wifi":
        return "로봇카 와이파이가 끊겨 스스로 멈췄어요"
    return "폰과 연결이 끊겨 스스로 멈췄어요"


def home_message(reason: str) -> str:
    """끊긴 채 시간이 지나 집으로 출발할 때 남길 말."""
    if reason == "wifi":
        return "로봇카 와이파이가 끊겨 집으로 돌아가요"
    return "폰과 연결이 끊겨 집으로 돌아가요"
