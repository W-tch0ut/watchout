"""cloud.auth 테스트: video/auth 메시지 읽기, 사용자 지정 토큰 로그인·새로 고침·24시간 (#200)."""

import json
import urllib.parse

from cloud import auth as cauth
from cloud.auth import KEEP_S, FirebaseSession, parse_video_auth
from cloud.tests.fakes import ALERT, PATIENT, FakeClock, FakeHttp, auth_payload, make_auth


def test_parse_good_message_bytes_and_str():
    parsed = parse_video_auth(auth_payload())
    assert parsed == make_auth()
    assert parse_video_auth(auth_payload().decode()) == make_auth()


def test_parse_cleans_bucket_and_db_url():
    parsed = parse_video_auth(auth_payload(bucket="gs://demo.appspot.com", db_url="https://x.app/"))
    assert parsed is not None
    assert parsed.bucket == "demo.appspot.com"
    assert parsed.db_url == "https://x.app"


def test_parse_ts_is_optional_and_tolerant():
    data = json.loads(auth_payload())
    del data["ts"]
    assert parse_video_auth(json.dumps(data)).ts == 0
    for bad in ["soon", -5, True, None]:
        data["ts"] = bad
        assert parse_video_auth(json.dumps(data)).ts == 0
    data["ts"] = 1.5e12
    assert parse_video_auth(json.dumps(data)).ts == 1_500_000_000_000


def test_bad_messages_give_none_not_errors():
    good = json.loads(auth_payload())
    bads = [b"", b"\xff\xfe", "not json", "[]", "null", 3, None]
    for key in ["token", "api_key", "bucket", "db_url", "patient", "alert"]:
        bads.append(json.dumps({k: v for k, v in good.items() if k != key}))
        bads.append(json.dumps({**good, key: ""}))
        bads.append(json.dumps({**good, key: 5}))
    bads += [
        json.dumps({**good, "patient": "a/b"}),
        json.dumps({**good, "alert": "../x"}),
        json.dumps({**good, "db_url": "http://plain.example"}),
        json.dumps({**good, "bucket": "gs://"}),
        json.dumps({**good, "bucket": "a/b"}),
    ]
    for bad in bads:
        assert parse_video_auth(bad) is None, bad


def test_repr_hides_token_and_ids():
    text = repr(make_auth())
    assert "custom-token" not in text
    assert "web-key" not in text
    assert PATIENT not in text
    assert ALERT not in text
    assert make_auth().short_alert == ALERT[:4]


def test_sign_in_with_custom_token_once():
    http, clock = FakeHttp(), FakeClock()
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    assert session.id_token() == "id1"
    assert session.id_token() == "id1"  # 아직 쓸 수 있으면 다시 받지 않는다
    method, url, headers, body = http.calls[0]
    assert len(http.calls) == 1
    assert method == "POST"
    assert url == cauth.SIGN_IN_URL + "web-key"
    assert headers["Content-Type"] == "application/json"
    assert json.loads(body) == {"token": "custom-token", "returnSecureToken": True}


def test_refresh_five_minutes_before_expiry():
    http, clock = FakeHttp(), FakeClock()
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    session.id_token()
    clock.advance(3600 - 301)
    assert session.id_token() == "id1"
    clock.advance(2)
    assert session.id_token() == "id2"
    method, url, headers, body = http.calls[-1]
    assert url == cauth.REFRESH_URL + "web-key"
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    form = urllib.parse.parse_qs(body.decode())
    assert form == {"grant_type": ["refresh_token"], "refresh_token": ["r1"]}


def test_refresh_network_error_keeps_still_valid_token():
    http, clock = FakeHttp(), FakeClock()
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    session.id_token()
    http.refresh_status = 0
    clock.advance(3600 - 60)
    assert session.id_token() == "id1"
    clock.advance(120)
    assert session.id_token() is None
    http.refresh_status = 200
    assert session.id_token() == "id2"  # 새로 고침 토큰은 남아 있어 다시 이어 간다


def test_rejected_custom_token_is_not_retried():
    http, clock = FakeHttp(), FakeClock()
    http.sign_in_status = 400
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    assert session.id_token() is None
    assert session.id_token() is None
    assert len(http.calls) == 1


def test_network_error_on_sign_in_is_retried():
    http, clock = FakeHttp(), FakeClock()
    http.sign_in_status = 0
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    assert session.id_token() is None
    http.sign_in_status = 200
    assert session.id_token() == "id1"


def test_tokens_dropped_after_24_hours():
    http, clock = FakeHttp(), FakeClock()
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    session.id_token()
    clock.advance(KEEP_S - 1)
    assert not session.expired
    clock.advance(1)
    assert session.expired
    calls = len(http.calls)
    assert session.id_token() is None
    assert len(http.calls) == calls


def test_forget_drops_tokens():
    http, clock = FakeHttp(), FakeClock()
    session = FirebaseSession(make_auth(), http=http, clock=clock)
    session.id_token()
    session.forget()
    assert session.id_token() is None


def test_default_http_never_raises_on_bad_url():
    status, body = cauth.urllib_http("GET", "http://127.0.0.1:9/none", {}, None, 0.5)
    assert status == 0 and body == b""
    assert cauth.urllib_http("GET", "not a url", {}, None, 0.5) == (0, b"")
