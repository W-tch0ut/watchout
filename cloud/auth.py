"""차가 Firebase에 쓰는 권한 (#200, docs/guardian-video.md "차가 서버에 쓰는 권한").

환자 폰이 MQTT `watchout/cars/{id}/video/auth`로 넘긴 사용자 지정 토큰(custom token)으로
Identity Toolkit에 로그인해 ID 토큰(1시간)을 받고, 끝나기 5분 전에 새로 고친다.
- 토큰은 **메모리에만** 둔다. 파일·로그에 남기지 않는다 (repr에도 나오지 않게 한다).
- 받은 지 **24시간**이 지나면 버린다 (그 뒤 실시간 영상·올리기는 안 됨).
- HTTP는 바꿔 끼울 수 있는 함수(`Http`)로 받아, 네트워크 없이 테스트한다.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

# (method, url, headers, body, timeout_s) -> (status, body). 네트워크 오류는 status 0
Http = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]

KEEP_S = 24 * 3600.0  # 토큰을 받은 뒤 이만큼 지나면 버린다
REFRESH_BEFORE_S = 5 * 60.0  # ID 토큰이 끝나기 이만큼 전에 새로 고친다
DEFAULT_ID_TOKEN_S = 3600.0
AUTH_TIMEOUT_S = 15.0

SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key="
REFRESH_URL = "https://securetoken.googleapis.com/v1/token?key="

# uid·알림 id: URL·저장 경로에 들어가므로 이 글자만 받는다 (서버 video.js와 같음)
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_REQUIRED = ("token", "api_key", "bucket", "db_url", "patient", "alert")


@dataclass(frozen=True)
class VideoAuth:
    """`video/auth` 메시지. api_key·bucket·db_url은 앱의 FirebaseOptions 값(비밀 아님)."""

    token: str = field(repr=False)
    api_key: str = field(repr=False)
    bucket: str
    db_url: str
    patient: str = field(repr=False)
    alert: str = field(repr=False)
    ts: int = 0  # 낙상 의심 ts (epoch ms). 출동 영상 고르기에 쓴다

    @property
    def short_alert(self) -> str:
        """로그용 알림 id 앞 4글자."""
        return self.alert[:4]


def parse_video_auth(payload: bytes | str) -> VideoAuth | None:
    """`video/auth` 메시지를 읽는다. 모양이 틀리면 None (예외를 내지 않는다)."""
    try:
        text = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
        data = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None
    values = {}
    for key in _REQUIRED:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            return None
        values[key] = value.strip()
    if not (_ID.match(values["patient"]) and _ID.match(values["alert"])):
        return None
    db_url = values["db_url"].rstrip("/")
    if not db_url.startswith("https://"):
        return None
    bucket = values["bucket"]
    if bucket.startswith("gs://"):
        bucket = bucket[len("gs://") :]
    if not bucket or "/" in bucket:
        return None
    ts = data.get("ts", 0)
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts < 0:
        ts = 0
    return VideoAuth(
        token=values["token"],
        api_key=values["api_key"],
        bucket=bucket,
        db_url=db_url,
        patient=values["patient"],
        alert=values["alert"],
        ts=int(ts),
    )


def urllib_http(
    method: str, url: str, headers: dict, body: bytes | None, timeout: float
) -> tuple[int, bytes]:
    """기본 HTTP. 예외를 내지 않고 네트워크 오류는 (0, b"")."""
    try:
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        except OSError:
            return e.code, b""
    except (OSError, ValueError):  # URLError·타임아웃은 OSError
        return 0, b""


def _json(body: bytes) -> dict:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _seconds(value: object) -> float:
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_ID_TOKEN_S
    return seconds if seconds > 0 else DEFAULT_ID_TOKEN_S


class FirebaseSession:
    """한 알림의 Firebase 로그인. 여러 스레드가 같이 쓴다."""

    def __init__(
        self,
        auth: VideoAuth,
        http: Http = urllib_http,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.auth = auth
        self._http = http
        self._clock = clock
        self._created = clock()
        self._lock = threading.Lock()
        self._custom_token: str | None = auth.token
        self._id_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at = 0.0

    @property
    def http(self) -> Http:
        """이 세션이 쓰는 HTTP 함수 (올리기·실시간도 같은 것을 쓴다)."""
        return self._http

    @property
    def expired(self) -> bool:
        return self._clock() - self._created >= KEEP_S

    def id_token(self) -> str | None:
        """쓸 수 있는 ID 토큰. 못 받으면 None (예외를 내지 않는다)."""
        with self._lock:
            if self.expired:
                self._forget()
                return None
            now = self._clock()
            if self._id_token and now < self._expires_at - REFRESH_BEFORE_S:
                return self._id_token
            if self._refresh_token and self._refresh(now):
                return self._id_token
            if self._custom_token and self._sign_in(now):
                return self._id_token
            if self._id_token and now < self._expires_at:
                return self._id_token  # 새로 고침이 잠깐 안 돼도 아직 쓸 수 있다
            return None

    def forget(self) -> None:
        """토큰을 모두 버린다 (끝낼 때)."""
        with self._lock:
            self._forget()

    def _forget(self) -> None:
        self._custom_token = self._id_token = self._refresh_token = None
        self._expires_at = 0.0

    def _sign_in(self, now: float) -> bool:
        body = json.dumps({"token": self._custom_token, "returnSecureToken": True}).encode()
        status, raw = self._http(
            "POST",
            SIGN_IN_URL + urllib.parse.quote(self.auth.api_key, safe=""),
            {"Content-Type": "application/json"},
            body,
            AUTH_TIMEOUT_S,
        )
        data = _json(raw)
        if status != 200 or not isinstance(data.get("idToken"), str):
            log.warning(
                "video auth: sign-in failed (status %s, alert %s)", status, self.auth.short_alert
            )
            if 400 <= status < 500:
                self._custom_token = None  # 끝났거나 틀린 토큰은 다시 쓰지 않는다
            return False
        self._id_token = data["idToken"]
        refresh = data.get("refreshToken")
        self._refresh_token = refresh if isinstance(refresh, str) else None
        self._expires_at = now + _seconds(data.get("expiresIn"))
        self._custom_token = None  # 한 번 쓰면 새로 고침 토큰으로 이어 간다
        log.info("video auth: signed in (alert %s)", self.auth.short_alert)
        return True

    def _refresh(self, now: float) -> bool:
        form = urllib.parse.urlencode(
            {"grant_type": "refresh_token", "refresh_token": self._refresh_token}
        ).encode()
        status, raw = self._http(
            "POST",
            REFRESH_URL + urllib.parse.quote(self.auth.api_key, safe=""),
            {"Content-Type": "application/x-www-form-urlencoded"},
            form,
            AUTH_TIMEOUT_S,
        )
        data = _json(raw)
        if status != 200 or not isinstance(data.get("id_token"), str):
            log.warning("video auth: refresh failed (status %s)", status)
            if 400 <= status < 500:
                self._refresh_token = None
                self._id_token = None
            return False
        self._id_token = data["id_token"]
        refresh = data.get("refresh_token")
        if isinstance(refresh, str):
            self._refresh_token = refresh
        self._expires_at = now + _seconds(data.get("expires_in"))
        return True
