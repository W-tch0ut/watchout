"""cloud.video_service 테스트: 차 노드 창구 (#200).

스레드 없이 한 걸음씩(live_step·upload_step) 부른다.
"""

from datetime import datetime

import pytest

from cloud import video_service as vs
from cloud.auth import KEEP_S
from cloud.clip_upload import KST
from cloud.tests.fakes import NOW_S, FakeClock, FakeHttp, auth_payload


def clip_file(folder, start_s: float):
    name = "dispatch_" + datetime.fromtimestamp(start_s, tz=KST).strftime("%Y%m%d-%H%M%S")
    path = folder / (name + ".mp4")
    path.write_bytes(b"mp4")
    return path


@pytest.fixture
def setup(tmp_path):
    http, clock = FakeHttp(), FakeClock()
    service = vs.VideoService(tmp_path, http=http, clock=clock, poll_s=1.0)
    return service, http, clock, tmp_path


def uploads(http):
    return http.methods("firebasestorage")


def test_bad_auth_is_ignored(setup):
    service, http, _, _ = setup
    assert not service.on_auth(b"garbage")
    assert not service.on_auth(None)
    service.live_step()
    service.upload_step()
    assert http.calls == []
    assert not service.wants_camera
    assert service.pending_uploads == 0


def test_nothing_happens_before_auth(setup):
    service, http, _, _ = setup
    assert not service.offer_frame(b"jpg")
    service.live_step()
    assert http.calls == []
    assert service.viewer_name is None


def test_live_view_flow(setup):
    service, http, clock, _ = setup
    assert service.on_auth(auth_payload())
    service.live_step()  # 로그인 + request 읽기
    assert not service.wants_camera
    assert not service.offer_frame(b"jpg")  # 아무도 안 보면 맡지 않는다

    http.request = {"until": int((NOW_S + 180) * 1000), "by": "엄마"}
    clock.advance(1.0)
    service.live_step()
    assert service.wants_camera and service.watching
    assert service.viewer_name == "엄마"

    assert service.offer_frame(b"jpg-1")
    assert service.offer_frame(b"jpg-2")  # 가장 최근 것만 보낸다
    service.live_step()
    assert http.methods("frame.json") == ["PUT"]
    assert b"anBnLTI" in http.calls[-1][3]  # base64("jpg-2")

    clock.advance(0.1)  # 0.2초가 안 됨 → 맡아 두기만
    assert service.offer_frame(b"jpg-3")
    service.live_step()
    assert http.methods("frame.json") == ["PUT"]
    clock.advance(0.1)
    service.live_step()
    assert http.methods("frame.json") == ["PUT", "PUT"]

    clock.advance(180)  # 3분 끝
    service.live_step()
    assert not service.wants_camera
    assert http.methods("frame.json")[-1] == "DELETE"


def test_request_polled_once_per_second(setup):
    service, http, clock, _ = setup
    service.on_auth(auth_payload())
    for _ in range(10):
        service.live_step()
        clock.advance(0.25)
    assert len(http.methods("request.json")) == 3  # 0초, 1초, 2초


def test_clip_uploaded_when_already_in_outbox(setup):
    service, http, _, outbox = setup
    clip = clip_file(outbox, NOW_S + 2)
    service.on_auth(auth_payload())
    service.upload_step()
    assert uploads(http) == ["POST"]
    assert not clip.exists()
    assert service.pending_uploads == 0


def test_waits_for_recording_then_uploads(setup):
    service, http, clock, outbox = setup
    service.on_auth(auth_payload())
    service.upload_step()
    assert uploads(http) == []
    clock.advance(200)
    clip = clip_file(outbox, NOW_S + 1)
    service.on_clip_kept(clip)
    service.upload_step()
    assert uploads(http) == ["POST"]


def test_clip_kept_in_other_folder_is_found(setup, tmp_path_factory):
    service, http, _, _ = setup
    other = tmp_path_factory.mktemp("other")
    service.on_auth(auth_payload())
    service.on_clip_kept(clip_file(other, NOW_S))
    service.upload_step()
    assert uploads(http) == ["POST"]


def test_gives_up_waiting_after_six_minutes(setup):
    service, http, clock, _ = setup
    service.on_auth(auth_payload())
    clock.advance(vs.CLIP_WAIT_S - 1)
    service.upload_step()
    assert service.pending_uploads == 1
    clock.advance(1)
    service.upload_step()
    assert service.pending_uploads == 0
    assert uploads(http) == []


def test_retries_every_30s_at_most_5_times(setup):
    service, http, clock, outbox = setup
    clip = clip_file(outbox, NOW_S)
    http.status = 500
    service.on_auth(auth_payload())
    for _ in range(20):
        service.upload_step()
        clock.advance(10)
    assert len(uploads(http)) == vs.UPLOAD_MAX_TRIES
    assert service.pending_uploads == 0
    assert clip.exists()  # 못 올린 영상은 녹화기가 하루 뒤 지운다


def test_retry_succeeds(setup):
    service, http, clock, outbox = setup
    clip = clip_file(outbox, NOW_S)
    http.status = 503
    service.on_auth(auth_payload())
    service.upload_step()
    http.status = 200
    clock.advance(29)
    service.upload_step()
    assert len(uploads(http)) == 1
    clock.advance(1)
    service.upload_step()
    assert len(uploads(http)) == 2
    assert not clip.exists()


def test_duplicate_auth_makes_one_job(setup):
    service, http, _, _ = setup
    assert service.on_auth(auth_payload())
    assert service.on_auth(auth_payload())
    assert service.pending_uploads == 1


def test_new_token_for_same_alert_reuses_job(setup):
    service, http, _, outbox = setup
    service.on_auth(auth_payload())
    service.on_auth(auth_payload(token="newer-token"))
    assert service.pending_uploads == 1
    clip_file(outbox, NOW_S)
    service.upload_step()
    assert b"newer-token" in http.calls[0][3]  # 새 토큰으로 로그인


def test_new_alert_adds_job_and_clears_old_frame(setup):
    service, http, clock, _ = setup
    http.request = {"until": int((NOW_S + 60) * 1000)}
    service.on_auth(auth_payload())
    service.live_step()
    service.offer_frame(b"jpg")
    service.live_step()
    service.on_auth(auth_payload(alert="otherAlert", ts=int((NOW_S + 600) * 1000)))
    assert service.pending_uploads == 2
    http.request = None
    service.live_step()
    assert "DELETE" in http.methods("frame.json")


def test_no_fall_ts_skips_upload_but_live_works(setup):
    service, http, clock, _ = setup
    service.on_auth(auth_payload(ts=0))
    assert service.pending_uploads == 0
    http.request = {"until": int((NOW_S + 60) * 1000)}
    service.live_step()
    assert service.wants_camera


def test_session_dropped_after_24h(setup):
    service, http, clock, _ = setup
    http.request = {"until": int((NOW_S + KEEP_S + 100) * 1000)}
    service.on_auth(auth_payload())
    service.live_step()
    assert service.wants_camera
    clock.advance(KEEP_S)
    service.live_step()
    assert not service.wants_camera
    service.upload_step()
    assert service.pending_uploads == 0


def test_bad_frame_is_dropped_without_error(setup):
    service, http, _, _ = setup
    http.request = {"until": int((NOW_S + 60) * 1000)}
    service.on_auth(auth_payload())
    service.live_step()
    assert service.offer_frame(object())
    service.live_step()
    assert http.methods("frame.json") == []
    assert not service.offer_frame(None)


def test_http_that_raises_does_not_escape_public_methods(setup, tmp_path):
    def broken(*args):
        raise RuntimeError("boom")

    service = vs.VideoService(tmp_path, http=broken, clock=FakeClock())
    assert service.on_auth(auth_payload())
    assert not service.wants_camera
    service.on_clip_kept(tmp_path / "x.mp4")
    service.offer_frame(b"jpg")
    service.close()


def test_threads_start_and_close(tmp_path):
    http = FakeHttp()
    http.request = {"until": int((NOW_S + 60) * 1000)}
    clock = FakeClock()
    service = vs.VideoService(tmp_path, http=http, clock=clock, poll_s=0.01)
    service.start()
    service.start()  # 두 번 불러도 괜찮다
    service.on_auth(auth_payload())
    for _ in range(200):
        if service.wants_camera:
            break
        vs.threading.Event().wait(0.01)
    assert service.wants_camera
    service.offer_frame(b"jpg")
    for _ in range(200):
        if http.methods("frame.json"):
            break
        vs.threading.Event().wait(0.01)
    service.close()
    assert http.methods("frame.json")[0] == "PUT"
    assert http.methods("frame.json")[-1] == "DELETE"  # 끝낼 때 남은 장면을 지운다
    assert not service.wants_camera
