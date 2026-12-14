"""cloud.remote_drive 테스트 (#205 보호자 조이스틱).

SSE 줄 읽기, 첫 값은 따르지 않기, seq가 바뀔 때만 넘기기, 보는 중일 때만, 지워지면 멈추기.
"""

import json

from cloud import remote_drive as rd
from cloud.auth import FirebaseSession
from cloud.tests.fakes import NOW_S, PATIENT, FakeClock, FakeHttp, make_auth
from cloud.video_service import VideoService
from demo.protocol import parse_command

DB = make_auth().db_url
NOW_MS = int(NOW_S * 1000)


def put(data, path="/"):
    return ["event: put", "data: " + json.dumps({"path": path, "data": data}), ""]


def value(vx=0.2, vy=0.0, wz=0.0, seq=1, ts=NOW_MS):
    return {"vx": vx, "vy": vy, "wz": wz, "seq": seq, "ts": ts}


class FakeStream:
    def __init__(self, lines):
        self.lines = [x.encode() if isinstance(x, str) else x for x in lines]
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append((url, timeout))
        yield from self.lines


def run(lines, active=lambda: True):
    sent = []
    stream = FakeStream(lines)
    clock = FakeClock()
    session = FirebaseSession(make_auth(), http=FakeHttp(), clock=clock)
    reason = rd.RemoteDrive(session, sent.append, active, stream, clock=clock).run()
    return [parse_command(p) for p in sent], reason, stream


def speeds(cmds):
    return [(c.args["vx"], c.args["vy"], c.args["wz"]) for c in cmds]


def test_listens_to_drive_slot_with_id_token():
    _, reason, stream = run(put(None))
    url, timeout = stream.urls[0]
    assert url == f"{DB}/live/{PATIENT}/drive.json?auth=id1"
    assert timeout == rd.STREAM_TIMEOUT_S
    assert reason == "closed"


def test_first_value_after_connect_is_not_followed():
    """연결하자마자 오는 값은 지난 값일 수 있다 → 따르지 않는다."""
    cmds, _, _ = run(put(value(seq=5)))
    assert cmds == []


def test_new_values_become_guardian_drive_commands():
    lines = put(None) + put(value(0.2, 0.0, 0.0, 1)) + put(value(0.0, -0.1, 0.5, 2))
    cmds, _, _ = run(lines)
    assert all(c.cmd == "drive" and c.source == "guardian" for c in cmds)
    assert speeds(cmds)[:2] == [(0.2, 0.0, 0.0), (0.0, -0.1, 0.5)]


def test_same_seq_again_is_ignored():
    lines = put(None) + put(value(seq=1)) + put(value(seq=1))
    cmds, _, _ = run(lines)
    assert len([c for c in cmds if c.args["vx"] != 0]) == 1


def test_seq_same_as_first_snapshot_is_ignored():
    lines = put(value(seq=7)) + put(value(seq=7)) + put(value(seq=8))
    cmds, _, _ = run(lines)
    assert speeds(cmds)[0] == (0.2, 0.0, 0.0) and len(cmds) == 2  # seq 8 + 끝날 때 멈춤


def test_release_zero_is_passed_and_no_extra_stop():
    lines = put(None) + put(value(0.2, seq=1)) + put(value(0.0, seq=2))
    cmds, _, _ = run(lines)
    assert speeds(cmds) == [(0.2, 0.0, 0.0), (0.0, 0.0, 0.0)]


def test_stream_end_while_moving_sends_one_zero():
    """끊기면 움직이던 조종을 멈춘다 (차는 0.5초 뒤 어차피 서지만 바로 멈춤)."""
    cmds, _, _ = run(put(None) + put(value(0.2, seq=1)))
    assert speeds(cmds) == [(0.2, 0.0, 0.0), (0.0, 0.0, 0.0)]


def test_deleted_slot_stops():
    lines = put(None) + put(value(0.2, seq=1)) + put(None)
    cmds, _, _ = run(lines)
    assert speeds(cmds) == [(0.2, 0.0, 0.0), (0.0, 0.0, 0.0)]


def test_patch_and_child_put_are_merged():
    lines = (
        put(value(seq=1))
        + ["event: patch", "data: " + json.dumps({"path": "/", "data": {"vx": 0.1, "seq": 2}}), ""]
        + put(3, path="/seq")
    )
    cmds, _, _ = run(lines)
    assert speeds(cmds)[:2] == [(0.1, 0.0, 0.0), (0.1, 0.0, 0.0)]


def test_out_of_range_or_bad_values_are_not_followed():
    for bad in (
        value(vx=1.0, seq=2),
        value(vy=0.5, seq=2),
        value(wz=3.0, seq=2),
        {"vx": "fast", "vy": 0, "wz": 0, "seq": 2},
        {"vx": True, "vy": 0, "wz": 0, "seq": 2},
        {"vx": 0.1, "vy": 0, "wz": 0},
        {"vx": 0.1, "vy": 0, "wz": 0, "seq": 2},  # ts 없음 (#258)
        {"vx": 0.1, "vy": 0, "wz": 0, "seq": 2, "ts": None},
    ):
        cmds, _, _ = run(put(None) + put(bad))
        assert cmds == [], bad


def test_stale_value_is_not_followed():
    """인터넷이 끊긴 동안 모였다가 늦게 온 값(쓴 지 1.5초 넘음)은 따르지 않는다 (#258)."""
    old = NOW_MS - int(rd.MAX_AGE_S * 1000) - 1
    cmds, _, _ = run(put(None) + put(value(seq=1, ts=old)) + put(value(seq=2, ts=old)))
    assert cmds == []


def test_value_just_within_max_age_is_followed():
    edge = NOW_MS - int(rd.MAX_AGE_S * 1000)
    cmds, _, _ = run(put(None) + put(value(seq=1, ts=edge)))
    assert speeds(cmds)[0] == (0.2, 0.0, 0.0)


def test_stale_value_while_moving_stops():
    old = NOW_MS - 5_000
    lines = put(None) + put(value(0.2, seq=1)) + put(value(0.2, seq=2, ts=old))
    cmds, _, _ = run(lines)
    assert speeds(cmds) == [(0.2, 0.0, 0.0), (0.0, 0.0, 0.0)]  # 멈춤 한 번, 끝날 때 더 없음


def test_slightly_future_ts_is_followed():
    """폰 시계를 서버 시계로 맞춰도 조금 앞설 수 있다 → 미래 값은 오래된 값이 아니다."""
    cmds, _, _ = run(put(None) + put(value(seq=1, ts=NOW_MS + 800)))
    assert speeds(cmds)[0] == (0.2, 0.0, 0.0)


def test_not_watching_is_not_followed_and_ends():
    cmds, reason, _ = run(put(None) + put(value(seq=1)), active=lambda: False)
    assert cmds == []
    assert reason == "not_watching"


def test_cancel_and_auth_revoked_end_the_stream():
    for event in ("cancel", "auth_revoked"):
        _, reason, _ = run(put(None) + [f"event: {event}", "data: null", ""])
        assert reason == event


def test_keep_alive_is_ignored():
    cmds, _, _ = run(["event: keep-alive", "data: null", ""] + put(None) + put(value(seq=1)))
    assert speeds(cmds)[0] == (0.2, 0.0, 0.0)


def test_network_error_is_reported_not_raised():
    def broken(url, timeout):
        raise OSError("down")

    session = FirebaseSession(make_auth(), http=FakeHttp(), clock=FakeClock())
    assert rd.RemoteDrive(session, print, lambda: True, broken).run() == "disconnected (OSError)"


def test_http_error_reports_status_without_url():
    import urllib.error

    def denied(url, timeout):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)

    session = FirebaseSession(make_auth(), http=FakeHttp(), clock=FakeClock())
    reason = rd.RemoteDrive(session, print, lambda: True, denied).run()
    assert reason == "http_401"  # 주소(토큰 포함)는 까닭에 넣지 않는다


def test_no_token_does_not_connect():
    http = FakeHttp()
    http.sign_in_status = 400
    session = FirebaseSession(make_auth(), http=http, clock=FakeClock())
    stream = FakeStream([])
    assert rd.RemoteDrive(session, print, lambda: True, stream).run() == "no_token"
    assert stream.urls == []


def test_sse_parser_joins_lines_until_blank():
    p = rd.SseParser()
    assert p.feed(b"event: put\n") is None
    assert p.feed(b'data: {"path":"/"}\r\n') is None
    assert p.feed(b"\n") == ("put", '{"path":"/"}')
    assert p.feed(b"\n") is None  # 빈 묶음


# ── VideoService에 붙이기 ──


def service_with(on_drive, stream, until_s=None):
    http, clock = FakeHttp(), FakeClock()
    if until_s is not None:
        http.request = {"until": int((clock.now + until_s) * 1000), "by": "엄마"}
    svc = VideoService("unused", http=http, clock=clock, on_drive=on_drive, drive_opener=stream)
    return svc, http, clock


def auth_bytes():
    from cloud.tests.fakes import auth_payload

    return auth_payload()


def test_service_listens_only_while_watching():
    sent = []
    stream = FakeStream(put(None) + put(value(seq=1)))
    svc, _, _ = service_with(sent.append, stream, until_s=None)
    assert svc.drive_step() is None  # 토큰 없음
    svc.on_auth(auth_bytes())
    svc.live_step()  # request 읽기: 아무도 안 봄
    assert svc.drive_step() is None
    assert stream.urls == []


def test_service_passes_guardian_drive_while_watching():
    sent = []
    stream = FakeStream(put(None) + put(value(seq=1)))
    svc, _, _ = service_with(sent.append, stream, until_s=180)
    svc.on_auth(auth_bytes())
    svc.live_step()
    assert svc.drive_step() == "closed"
    assert parse_command(sent[0]).source == "guardian"


def test_service_without_on_drive_never_listens():
    stream = FakeStream(put(None))
    svc, _, _ = service_with(None, stream, until_s=180)
    svc.on_auth(auth_bytes())
    svc.live_step()
    assert svc.drive_step() is None
    assert stream.urls == []


def test_huge_numbers_are_ignored_without_exception():
    """실수 범위 밖 정수는 float()가 OverflowError를 냈다 (#262)."""
    huge = 10**400
    assert rd.parse_drive({"vx": huge, "vy": 0, "wz": 0, "seq": 1}) is None
    assert rd.parse_drive({"vx": 0.1, "vy": 0, "wz": 0, "seq": huge}) is None
