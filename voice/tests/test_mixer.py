"""mixer 테스트: 줄마다 소리를 들고 있다가 더해 내보내기 (#252 음악 + 효과음)."""

import array

from voice.mixer import Mixer


def pcm(*values):
    return array.array("h", values).tobytes()


def values(data):
    return list(array.array("h", data))


def test_silence_when_nothing_plays():
    m = Mixer(channels=2)
    assert values(m.read(3)) == [0] * 6
    assert not m.busy


def test_one_track_plays_then_ends_and_pads_with_silence():
    m = Mixer(channels=1)
    m.play("fx", pcm(1, 2, 3))
    assert m.playing("fx")
    assert values(m.read(2)) == [1, 2]
    assert values(m.read(2)) == [3, 0]
    assert not m.playing("fx") and not m.busy


def test_two_tracks_are_added_together():
    m = Mixer(channels=1)
    m.play("music", pcm(10, 10, 10, 10))
    m.play("fx", pcm(1, 2))
    assert values(m.read(4)) == [11, 12, 10, 10]


def test_sum_is_cut_at_the_limit():
    # 스피커 보호: 더한 값이 limit을 넘지 않는다
    m = Mixer(channels=1, limit=100)
    m.play("music", pcm(80, -80))
    m.play("fx", pcm(80, -80))
    assert values(m.read(2)) == [100, -100]
    m.play("fx", pcm(300, -300))  # 하나만 있어도 limit 밖이면 자른다
    assert values(m.read(2)) == [100, -100]


def test_loop_repeats_until_frames_run_out():
    m = Mixer(channels=1)
    m.play("music", pcm(1, 2), loop=True, until_frames=5)
    assert values(m.read(3)) == [1, 2, 1]
    assert values(m.read(3)) == [2, 1, 0]
    assert not m.playing("music")


def test_new_sound_on_the_same_track_replaces_and_stop_removes():
    m = Mixer(channels=1)
    m.play("fx", pcm(1, 1, 1))
    m.play("fx", pcm(5))
    assert values(m.read(2)) == [5, 0]
    m.play("music", pcm(1, 1), loop=True)
    m.stop("music")
    assert not m.busy
    m.play("music", pcm(1, 1), loop=True)
    m.clear()
    assert not m.busy


def test_stereo_keeps_whole_frames():
    m = Mixer(channels=2)
    m.play("fx", pcm(1, 2, 3))  # 반쪽 프레임(3)은 버린다
    assert values(m.read(2)) == [1, 2, 0, 0]


def test_empty_sound_does_not_play():
    m = Mixer(channels=1)
    m.play("fx", b"")
    assert not m.busy
