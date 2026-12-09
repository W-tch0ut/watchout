"""cloud.clip_upload 테스트: outbox에서 맞는 영상 고르기, Storage에 올리고 지우기 (#200).

진짜 영상 대신 몇 바이트짜리 가짜 파일을 녹화기 이름 모양으로 만든다.
"""

import urllib.parse
from datetime import datetime

import pytest

from cloud import clip_upload as cu
from cloud.auth import FirebaseSession
from cloud.tests.fakes import ALERT, NOW_S, PATIENT, FakeClock, FakeHttp, make_auth

FALL_MS = int(NOW_S * 1000)


def clip_file(folder, start_s: float, data: bytes = b"mp4") -> object:
    name = "dispatch_" + datetime.fromtimestamp(start_s, tz=cu.KST).strftime("%Y%m%d-%H%M%S")
    path = folder / (name + ".mp4")
    path.write_bytes(data)
    return path


def test_clip_name_time_matches_recorder():
    pytest.importorskip("numpy")
    from car.dispatch_recorder import clip_name

    name = clip_name(NOW_S + 0.4)
    assert cu.clip_start_s(cu.Path(name)) == int(NOW_S)


def test_clip_start_ignores_other_names():
    for name in ["dispatch_2026.mp4", "other_20261208-143341.mp4", "dispatch_20261399-990000.mp4"]:
        assert cu.clip_start_s(cu.Path(name)) is None


def test_find_clip_window_and_nearest(tmp_path):
    clip_file(tmp_path, NOW_S - 61)  # 너무 이름
    near = clip_file(tmp_path, NOW_S + 3)
    clip_file(tmp_path, NOW_S - 30)
    clip_file(tmp_path, NOW_S + 301)  # 너무 늦음
    (tmp_path / "notes.txt").write_text("x")
    assert cu.find_clip(tmp_path, FALL_MS) == near


def test_find_clip_edges(tmp_path):
    late = clip_file(tmp_path, NOW_S + 300)
    assert cu.find_clip(tmp_path, FALL_MS) == late
    late.unlink()
    early = clip_file(tmp_path, NOW_S - 15)
    assert cu.find_clip(tmp_path, FALL_MS) == early


def test_find_clip_skips_previous_fall(tmp_path):
    # 바로 앞 낙상(54초 앞)의 영상은 이번 것이 아니다. 이번 영상이 아직 녹화 중이면 기다린다
    clip_file(tmp_path, NOW_S - 54)
    assert cu.find_clip(tmp_path, FALL_MS) is None


def test_find_clip_none(tmp_path):
    assert cu.find_clip(tmp_path, FALL_MS) is None
    clip_file(tmp_path, NOW_S)
    assert cu.find_clip(tmp_path, 0) is None
    assert cu.find_clip(tmp_path / "missing", FALL_MS) is None


def session(http):
    return FirebaseSession(make_auth(), http=http, clock=FakeClock())


def test_upload_posts_to_storage_and_deletes(tmp_path):
    http = FakeHttp()
    path = clip_file(tmp_path, NOW_S, b"video-bytes")
    assert cu.upload_clip(session(http), path)
    method, url, headers, body = http.calls[-1]
    assert method == "POST"
    base, query = url.split("?")
    assert base == "https://firebasestorage.googleapis.com/v0/b/demo.appspot.com/o"
    params = urllib.parse.parse_qs(query)
    assert params == {"uploadType": ["media"], "name": [f"dispatch/{PATIENT}/{ALERT}.mp4"]}
    assert "%2F" in query  # 경로의 / 는 이름 안에서 인코딩한다
    assert headers == {"Authorization": "Firebase id1", "Content-Type": "video/mp4"}
    assert body == b"video-bytes"
    assert not path.exists()


def test_failed_upload_keeps_clip(tmp_path):
    http = FakeHttp()
    http.status = 403
    path = clip_file(tmp_path, NOW_S)
    assert not cu.upload_clip(session(http), path)
    assert path.exists()


def test_no_token_no_upload(tmp_path):
    http = FakeHttp()
    http.sign_in_status = 400
    path = clip_file(tmp_path, NOW_S)
    assert not cu.upload_clip(session(http), path)
    assert http.methods("firebasestorage") == []
    assert path.exists()


def test_too_big_or_empty_or_missing_clip_is_not_sent(tmp_path):
    http = FakeHttp()
    big = clip_file(tmp_path, NOW_S)
    with open(big, "r+b") as f:
        f.truncate(cu.MAX_CLIP_BYTES + 1)
    assert not cu.upload_clip(session(http), big)
    empty = clip_file(tmp_path, NOW_S + 1, b"")
    assert not cu.upload_clip(session(http), empty)
    assert not cu.upload_clip(session(http), tmp_path / "gone.mp4")
    assert http.calls == []
