"""보호자 실시간 영상 화면의 조이스틱 받기 (#205, docs/guardian-video.md "보호자 조이스틱").

보호자는 실시간 영상을 보는 동안 조이스틱을 밀면 Realtime Database `live/{환자}/drive`에
`{"vx":..,"vy":..,"wz":..,"seq":n,"ts":<ms>}`을 쓴다
(손가락이 닿아 있는 동안 0.2초마다 seq를 하나씩 올려 새로 쓴다. `ts`는 폰이 쓴 때를
폰 시계 + Firebase 서버 시계 차이로 맞춘 epoch ms, #258).
차는 이 칸을 **스트리밍(SSE)**으로 듣고, 새 값(seq가 바뀜)마다 폰 조이스틱과 같은 `drive` 명령
(`source:"guardian"`)을 만들어 차 노드에 넘긴다. 차 노드는 받은 명령을 MQTT 명령과 똑같이 처리한다.

안전
- 차 노드는 보호자 `drive` 하나에 **1초**만 간다(`car.motion.GUARDIAN_DRIVE_HOLD_S`, #205).
  보호자 폰·인터넷이 끊겨 새 값이 안 오면 차는 스스로 선다.
- 쓴 지 **1.5초**보다 오래된 값(`ts`)은 따르지 않는다 (#258). 보호자 폰이 인터넷이 끊긴 동안
  Firebase가 쓰기를 모아 두었다가 다시 이어지면 한꺼번에 보내므로, 지난 속도로 움직이지 않게 한다.
  움직이던 중에 오래된 값이 오면 0 속도를 넘긴다. 차 시계가 맞아야 한다(NTP). 차 시계가 많이 틀리면
  모든 값이 오래된 것으로 보여 조이스틱이 안 먹는다(움직이지 않는 쪽으로 틀린다).
  규칙(database.rules.json)도 서버 시각과 10초보다 다른 `ts`는 쓰지 못하게 한다.
- 보는 중(`request.until` > 지금)일 때만 넘긴다.
  규칙도 보는 보호자만 쓰게 한다 (database.rules.json).
- 연결하자마자 오는 첫 값은 지난 값일 수 있어서 따르지 않는다 (seq만 기억한다).
- 칸이 지워지거나 값이 이상하면, 움직이던 중이면 0 속도(조종 멈춤)를 한 번 넘긴다.
- 로그에 토큰·주소를 남기지 않는다.
"""

from __future__ import annotations

import json
import logging
import math
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator

from cloud.auth import FirebaseSession
from demo.protocol import drive

log = logging.getLogger(__name__)

SOURCE = "guardian"
# Firebase는 30초마다 keep-alive를 보낸다. 그보다 길게 아무것도 안 오면 끊긴 것으로 본다
STREAM_TIMEOUT_S = 45.0
# 보호자 폰이 보내는 값의 상한 (database.rules.json과 같다). 차도 plan_drive로 한 번 더 자른다
MAX_VX = 0.3
MAX_VY = 0.15
MAX_WZ = 1.0
# 보호자 폰이 쓴 지 이만큼보다 오래된 값은 따르지 않는다 (#258, 인터넷 끊김 뒤 몰려온 지난 값)
MAX_AGE_S = 1.5

# (url, timeout_s) -> 받은 줄들. 연결 실패·끊김은 OSError
Opener = Callable[[str, float], Iterable[bytes]]


def urllib_stream(url: str, timeout: float) -> Iterator[bytes]:
    """Realtime Database REST 스트리밍 (Accept: text/event-stream)."""
    request = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        yield from response


def _number(value: object, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    if not math.isfinite(v) or abs(v) > limit:
        return None
    return v


def parse_drive(value: object) -> tuple[float, float, float, int, float] | None:
    """`drive` 칸 값 → (vx, vy, wz, seq, ts_ms). 모양이 틀리거나 상한을 넘거나 ts가 없으면 None."""
    if not isinstance(value, dict):
        return None
    vx = _number(value.get("vx"), MAX_VX)
    vy = _number(value.get("vy"), MAX_VY)
    wz = _number(value.get("wz"), MAX_WZ)
    seq = value.get("seq")
    if vx is None or vy is None or wz is None:
        return None
    if isinstance(seq, bool) or not isinstance(seq, int | float) or not math.isfinite(seq):
        return None
    ts = value.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, int | float) or not math.isfinite(ts):
        return None
    return vx, vy, wz, int(seq), float(ts)


class SseParser:
    """서버가 보낸 줄 → (event, data) 한 묶음씩. 빈 줄이 묶음의 끝이다."""

    def __init__(self) -> None:
        self._event: str | None = None
        self._data: list[str] = []

    def feed(self, raw: bytes | str) -> tuple[str, str] | None:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes | bytearray) else raw
        line = line.rstrip("\r\n")
        if not line:
            event, data = self._event, "\n".join(self._data)
            self._event, self._data = None, []
            return (event, data) if event else None
        if line.startswith("event:"):
            self._event = line[6:].strip()
        elif line.startswith("data:"):
            self._data.append(line[5:].strip())
        return None


class RemoteDrive:
    """`live/{환자}/drive` 한 번 연결해 듣기. 연결마다 새로 만든다 (첫 값을 따르지 않게)."""

    def __init__(
        self,
        session: FirebaseSession,
        on_drive: Callable[[str], None],
        is_active: Callable[[], bool],
        opener: Opener = urllib_stream,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._session = session
        self._clock = clock
        self._on_drive = on_drive
        self._is_active = is_active
        self._opener = opener
        self._value: dict | None = None
        self._seq: int | None = None
        self._first = True
        self._moving = False

    def run(self) -> str:
        """끊기거나 보기가 끝날 때까지 듣는다. 끝난 까닭을 돌려준다 (예외를 내지 않는다)."""
        token = self._session.id_token()
        if token is None:
            return "no_token"
        auth = self._session.auth
        url = f"{auth.db_url}/live/{auth.patient}/drive.json?auth={token}"
        parser = SseParser()
        try:
            for raw in self._opener(url, STREAM_TIMEOUT_S):
                got = parser.feed(raw)
                if got is not None:
                    event, data = got
                    if event in ("cancel", "auth_revoked"):
                        return event  # 권한이 없어졌거나 토큰이 끝남 → 새 토큰으로 다시
                    self.handle(event, data)
                if not self._is_active():
                    return "not_watching"
        except urllib.error.HTTPError as e:
            # 401 = 규칙·토큰 문제, 404 = 주소 문제. 주소(토큰이 들어 있음)는 찍지 않는다
            return f"http_{e.code}"
        except OSError as e:
            return f"disconnected ({type(e).__name__})"
        except Exception:  # noqa: BLE001 — 어떤 값이 와도 차 노드를 죽이지 않는다
            log.warning("guardian drive: stream failed", exc_info=True)
            return "error"
        finally:
            self._halt()
        return "closed"

    def handle(self, event: str, data: str) -> None:
        """put·patch 하나를 받는다 (keep-alive 등은 무시)."""
        if event not in ("put", "patch"):
            return
        try:
            message = json.loads(data)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        path, value = message.get("path"), message.get("data")
        if path == "/":
            if event == "put":
                self._value = value if isinstance(value, dict) else None
            elif isinstance(value, dict):
                self._value = {**(self._value or {}), **value}
        elif isinstance(path, str) and path.count("/") == 1:
            merged = dict(self._value or {})
            merged[path[1:]] = value
            self._value = merged
        self._apply()

    def _apply(self) -> None:
        parsed = parse_drive(self._value)
        if self._first:
            # 연결하자마자 온 값은 지난 값일 수 있다: seq만 기억하고 따르지 않는다
            self._first = False
            self._seq = parsed[3] if parsed else None
            return
        if parsed is None:
            self._halt()  # 지워졌거나 이상한 값
            return
        vx, vy, wz, seq, ts_ms = parsed
        if seq == self._seq:
            return  # 같은 값이 다시 옴
        self._seq = seq
        if not self._is_active():
            return
        if self._clock() * 1000.0 - ts_ms > MAX_AGE_S * 1000.0:
            # 인터넷이 끊긴 동안 모였다가 늦게 온 지난 값: 따르지 않고, 움직이던 중이면 멈춘다
            self._halt()
            return
        self._send(vx, vy, wz)

    def _halt(self) -> None:
        """움직이던 중이면 0 속도를 한 번 넘긴다 (조종만 멈춤)."""
        if self._moving:
            self._send(0.0, 0.0, 0.0)

    def _send(self, vx: float, vy: float, wz: float) -> None:
        self._moving = not (vx == 0.0 and vy == 0.0 and wz == 0.0)
        try:
            self._on_drive(drive(vx, vy, wz, source=SOURCE))
        except Exception:  # noqa: BLE001
            log.warning("guardian drive: on_drive failed", exc_info=True)
