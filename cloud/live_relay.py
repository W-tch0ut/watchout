"""실시간 영상 프레임 보내기 (#200, docs/guardian-video.md "실시간 영상").

Realtime Database REST로
- `live/{환자}/request`를 읽어 보호자가 보고 있는지(until > 지금) 안다 (1초마다, 부르는 쪽이 정함)
- 보는 동안 `live/{환자}/frame`에 JPEG(Base64)를 **덮어쓴다** (초당 5장까지, 200KB 이하)
- 보기가 끝나면 `frame`을 한 번 지운다 (마지막 장면도 남기지 않는다)
지나간 장면은 어디에도 남기지 않는다.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from collections.abc import Callable

from cloud.auth import FirebaseSession, Http

log = logging.getLogger(__name__)

MAX_FPS = 5.0  # 1초에 이만큼까지만 보낸다
MIN_INTERVAL_S = 1.0 / MAX_FPS
_TICK_SLACK_S = 0.001  # 10장/초 카메라가 0.2초마다 한 장씩 꼭 맞게 들어가도록 (소수 오차)
MAX_FRAME_BYTES = 200 * 1024  # database.rules.json과 같음 (JPEG 바이트 기준)
FRAME_WIDTH = 480  # 이 폭보다 크면 줄인다
JPEG_QUALITY = 60
LIVE_TIMEOUT_S = 5.0


def encode_frame(frame_or_jpeg: object) -> bytes | None:
    """BGR ndarray → 가로 480px·품질 60 JPEG. 이미 JPEG bytes면 그대로. 못 바꾸면 None."""
    if isinstance(frame_or_jpeg, (bytes, bytearray, memoryview)):
        return bytes(frame_or_jpeg)
    try:
        import cv2  # 차 컨테이너에만 있으면 된다 (프레임을 줄일 때만 부른다)

        image = frame_or_jpeg
        height, width = image.shape[:2]  # type: ignore[attr-defined]
        if width > FRAME_WIDTH:
            new_height = max(1, round(height * FRAME_WIDTH / width))
            image = cv2.resize(image, (FRAME_WIDTH, new_height), interpolation=cv2.INTER_AREA)
        ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    except Exception:  # noqa: BLE001 — 어떤 프레임이 와도 차 노드를 죽이지 않는다
        log.warning("live: cannot encode frame")
        return None
    return buffer.tobytes() if ok else None


def _until_ms(raw: bytes) -> tuple[int, str | None]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 0, None
    if not isinstance(data, dict):
        return 0, None
    until = data.get("until")
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        until = 0
    by = data.get("by")
    return int(until), by if isinstance(by, str) else None


class LiveRelay:
    """한 환자의 실시간 영상 칸. poll과 offer_frame을 다른 스레드에서 불러도 된다."""

    def __init__(
        self,
        session: FirebaseSession,
        http: Http | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._session = session
        self._http = http or session.http
        self._clock = clock
        self._lock = threading.Lock()
        self._until_ms = 0
        self._by: str | None = None
        self._last_sent_s: float | None = None
        self._frame_left = False  # 서버 frame 칸에 우리가 쓴 장면이 남아 있을 수 있다

    @property
    def active(self) -> bool:
        """보호자가 보고 있다 (request.until이 지금보다 뒤)."""
        with self._lock:
            return self._clock() * 1000.0 < self._until_ms

    @property
    def viewer_name(self) -> str | None:
        """지금 보는 보호자 이름 (request.by). 보는 사람이 없으면 None."""
        with self._lock:
            return self._by if self._clock() * 1000.0 < self._until_ms else None

    def ready_for_frame(self) -> bool:
        """보는 중이고 지난 장면에서 0.2초가 지났다 (프레임을 줄이기 전에 먼저 본다)."""
        now = self._clock()
        with self._lock:
            if now * 1000.0 >= self._until_ms:
                return False
            return (
                self._last_sent_s is None
                or now - self._last_sent_s >= MIN_INTERVAL_S - _TICK_SLACK_S
            )

    def _url(self, leaf: str, token: str) -> str:
        auth = self._session.auth
        return f"{auth.db_url}/live/{auth.patient}/{leaf}.json?auth={token}"

    def poll(self) -> bool:
        """request를 한 번 읽는다. 읽었으면 True. 보기가 끝났으면 frame을 지운다."""
        token = self._session.id_token()
        if token is None:
            self.clear_if_idle()
            return False
        status, raw = self._http("GET", self._url("request", token), {}, None, LIVE_TIMEOUT_S)
        if status == 200:
            until, by = _until_ms(raw)
            with self._lock:
                self._until_ms, self._by = until, by
        else:
            log.warning("live: request read failed (status %s)", status)
        self.clear_if_idle()
        return status == 200

    def offer_frame(self, jpeg: bytes) -> bool:
        """보는 중이면 frame에 덮어쓴다. 보냈으면 True (초당 5장을 넘거나 200KB를 넘으면 버림)."""
        now = self._clock()
        with self._lock:
            if now * 1000.0 >= self._until_ms:
                return False
            if (
                self._last_sent_s is not None
                and now - self._last_sent_s < MIN_INTERVAL_S - _TICK_SLACK_S
            ):
                return False
            if not jpeg or len(jpeg) > MAX_FRAME_BYTES:
                return False
            self._last_sent_s = now
        token = self._session.id_token()
        if token is None:
            return False
        body = json.dumps(
            {"jpg": base64.b64encode(jpeg).decode("ascii"), "ts": int(now * 1000)}
        ).encode()
        with self._lock:
            self._frame_left = True
        status, _ = self._http(
            "PUT",
            self._url("frame", token),
            {"Content-Type": "application/json"},
            body,
            LIVE_TIMEOUT_S,
        )
        if status != 200:
            log.warning("live: frame write failed (status %s)", status)
            return False
        return True

    def clear_if_idle(self) -> None:
        """보기가 끝났고 보낸 장면이 남아 있으면 frame을 지운다 (한 번, 실패하면 다음에 또)."""
        with self._lock:
            if not self._frame_left or self._clock() * 1000.0 < self._until_ms:
                return
        self.clear()

    def clear(self) -> bool:
        """frame을 지운다 (끝낼 때)."""
        with self._lock:
            self._until_ms = 0
            if not self._frame_left:
                return True
        token = self._session.id_token()
        if token is None:
            return False
        status, _ = self._http("DELETE", self._url("frame", token), {}, None, LIVE_TIMEOUT_S)
        if status != 200:
            log.warning("live: frame delete failed (status %s)", status)
            return False
        with self._lock:
            self._frame_left = False
        return True
