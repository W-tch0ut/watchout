"""cloud 테스트용 가짜 시계·HTTP (네트워크를 쓰지 않는다)."""

from __future__ import annotations

import json

from cloud.auth import VideoAuth

NOW_S = 1_796_000_000.0
PATIENT = "patientUid123"
ALERT = "alertId456"


class FakeClock:
    def __init__(self, now: float = NOW_S) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeHttp:
    """보낸 요청을 기록하고, 정해 둔 답을 돌려준다.

    - 로그인·새로 고침은 늘 성공 (sign_in_status로 바꿀 수 있음)
    - request.json은 self.request (dict 또는 None)
    - 그 밖(frame·업로드)은 self.status
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, bytes | None]] = []
        self.sign_in_status = 200
        self.refresh_status = 200
        self.request: dict | None = None
        self.request_status = 200
        self.status = 200
        self.token_n = 0

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if "signInWithCustomToken" in url:
            if self.sign_in_status != 200:
                return self.sign_in_status, b'{"error":{}}'
            self.token_n += 1
            reply = {"idToken": f"id{self.token_n}", "refreshToken": "r1", "expiresIn": "3600"}
            return 200, json.dumps(reply).encode()
        if "securetoken" in url:
            if self.refresh_status != 200:
                return self.refresh_status, b""
            self.token_n += 1
            reply = {"id_token": f"id{self.token_n}", "refresh_token": "r2", "expires_in": "3600"}
            return 200, json.dumps(reply).encode()
        if "/request.json" in url:
            return self.request_status, json.dumps(self.request).encode()
        return self.status, b"{}"

    def methods(self, part: str) -> list[str]:
        return [m for m, url, _, _ in self.calls if part in url]


def make_auth(**over) -> VideoAuth:
    values = dict(
        token="custom-token",
        api_key="web-key",
        bucket="demo.appspot.com",
        db_url="https://demo-default-rtdb.asia-southeast1.firebasedatabase.app",
        patient=PATIENT,
        alert=ALERT,
        ts=int(NOW_S * 1000),
    )
    values.update(over)
    return VideoAuth(**values)


def auth_payload(**over) -> bytes:
    auth = make_auth(**over)
    return json.dumps(
        {
            "token": auth.token,
            "api_key": auth.api_key,
            "bucket": auth.bucket,
            "db_url": auth.db_url,
            "patient": auth.patient,
            "alert": auth.alert,
            "ts": auth.ts,
        }
    ).encode()
