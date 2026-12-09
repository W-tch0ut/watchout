"""cloud.live_relay 테스트 (#200).

request 읽기, 초당 5장·200KB, 끝나면 frame 지우기, 프레임 줄이기.
"""

import base64
import json

import pytest

from cloud import live_relay as lr
from cloud.auth import FirebaseSession
from cloud.tests.fakes import NOW_S, PATIENT, FakeClock, FakeHttp, make_auth

DB = make_auth().db_url


def relay_with(until_s: float | None = None):
    http, clock = FakeHttp(), FakeClock()
    if until_s is not None:
        http.request = {"until": int(until_s * 1000), "by": "엄마"}
    relay = lr.LiveRelay(FirebaseSession(make_auth(), http=http, clock=clock), clock=clock)
    return relay, http, clock


def test_poll_reads_request_with_id_token():
    relay, http, _ = relay_with(NOW_S + 180)
    assert not relay.active
    assert relay.poll()
    assert relay.active
    assert relay.viewer_name == "엄마"
    method, url, _, body = http.calls[-1]
    assert method == "GET" and body is None
    assert url == f"{DB}/live/{PATIENT}/request.json?auth=id1"


def test_past_or_missing_request_is_not_active():
    relay, http, _ = relay_with(NOW_S - 1)
    relay.poll()
    assert not relay.active
    for bad in [None, {"until": "later"}, {"until": True}, [1, 2]]:
        http.request = bad
        relay.poll()
        assert not relay.active
        assert relay.viewer_name is None


def test_failed_poll_keeps_last_until():
    relay, http, clock = relay_with(NOW_S + 10)
    relay.poll()
    http.request_status = 500
    assert not relay.poll()
    assert relay.active
    clock.advance(11)
    assert not relay.active


def test_frame_is_sent_as_base64_with_ts():
    relay, http, _ = relay_with(NOW_S + 180)
    relay.poll()
    assert relay.offer_frame(b"\xff\xd8jpeg")
    method, url, headers, body = http.calls[-1]
    assert method == "PUT"
    assert url == f"{DB}/live/{PATIENT}/frame.json?auth=id1"
    assert headers["Content-Type"] == "application/json"
    data = json.loads(body)
    assert base64.b64decode(data["jpg"]) == b"\xff\xd8jpeg"
    assert data["ts"] == int(NOW_S * 1000)


def test_at_most_five_frames_per_second():
    relay, http, clock = relay_with(NOW_S + 180)
    relay.poll()
    sent = 0
    for _ in range(30):  # 3초 동안 1초에 10장
        sent += relay.offer_frame(b"jpg")
        clock.advance(0.1)
    assert sent == 15
    assert len(http.methods("frame.json")) == 15


def test_ready_for_frame_follows_rate_and_activity():
    relay, _, clock = relay_with(NOW_S + 180)
    assert not relay.ready_for_frame()
    relay.poll()
    assert relay.ready_for_frame()
    relay.offer_frame(b"jpg")
    assert not relay.ready_for_frame()
    clock.advance(lr.MIN_INTERVAL_S)
    assert relay.ready_for_frame()


def test_big_empty_or_inactive_frames_are_dropped():
    relay, http, _ = relay_with(None)
    assert not relay.offer_frame(b"jpg")  # 보는 사람 없음
    http.request = {"until": int((NOW_S + 60) * 1000)}
    relay.poll()
    assert not relay.offer_frame(b"x" * (lr.MAX_FRAME_BYTES + 1))
    assert not relay.offer_frame(b"")
    assert http.methods("frame.json") == []
    assert relay.offer_frame(b"x" * lr.MAX_FRAME_BYTES)


def test_failed_frame_write_returns_false():
    relay, http, _ = relay_with(NOW_S + 60)
    relay.poll()
    http.status = 500
    assert not relay.offer_frame(b"jpg")


def test_frame_deleted_once_when_viewing_ends():
    relay, http, clock = relay_with(NOW_S + 5)
    relay.poll()
    relay.offer_frame(b"jpg")
    clock.advance(6)
    relay.poll()
    relay.poll()
    assert http.methods("frame.json") == ["PUT", "DELETE"]


def test_frame_delete_retried_after_failure():
    relay, http, clock = relay_with(NOW_S + 5)
    relay.poll()
    relay.offer_frame(b"jpg")
    clock.advance(6)
    http.status = 500
    relay.poll()
    http.status = 200
    relay.poll()
    relay.poll()
    assert http.methods("frame.json") == ["PUT", "DELETE", "DELETE"]


def test_stopped_by_guardian_clears_frame():
    relay, http, _ = relay_with(NOW_S + 100)
    relay.poll()
    relay.offer_frame(b"jpg")
    http.request = {"until": int(NOW_S * 1000), "by": None}  # stopLiveView: until = 지금
    relay.poll()
    assert not relay.active
    assert http.methods("frame.json")[-1] == "DELETE"


def test_clear_without_frame_sends_nothing():
    relay, http, _ = relay_with(NOW_S + 100)
    relay.poll()
    assert relay.clear()
    assert http.methods("frame.json") == []
    assert not relay.active


def test_encode_passes_jpeg_bytes_through():
    assert lr.encode_frame(b"\xff\xd8abc") == b"\xff\xd8abc"
    assert lr.encode_frame(bytearray(b"ab")) == b"ab"


def test_encode_garbage_gives_none():
    assert lr.encode_frame(object()) is None
    assert lr.encode_frame(None) is None


def test_encode_shrinks_to_480_wide_jpeg():
    np = pytest.importorskip("numpy")
    cv2 = pytest.importorskip("cv2")
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    jpeg = lr.encode_frame(frame)
    assert jpeg is not None and jpeg[:2] == b"\xff\xd8"
    decoded = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape[:2] == (360, 480)
    small = lr.encode_frame(np.zeros((240, 320, 3), dtype=np.uint8))
    decoded = cv2.imdecode(np.frombuffer(small, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape[:2] == (240, 320)  # 작은 화면은 키우지 않는다
