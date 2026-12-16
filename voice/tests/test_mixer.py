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


def test_finish_plays_to_the_next_bar_then_the_ending_without_a_gap():
    # 2026-12-15 사용자: 재롱 음악이 뚝 끊김 → 다음 마디 첫 박까지 틀고 마무리 소리로 잇는다
    m = Mixer(channels=1)
    m.play("music", pcm(1, 2, 3, 4, 5, 6), loop=True)
    assert values(m.read(3)) == [1, 2, 3]
    m.finish("music", bar_frames=4, then=pcm(9, 8))  # 4칸이 한 마디: 지금 3칸째 → 1칸 더
    assert values(m.read(5)) == [4, 9, 8, 0, 0]  # 마디 끝 바로 다음에 빈틈없이 마무리
    assert not m.playing("music")


def test_finish_counts_bars_from_the_start_of_the_song_across_loops():
    m = Mixer(channels=1)
    # 곡 길이(4칸)가 마디(2칸)의 배수라 반복해도 마디가 이어진다 (실제 곡: 12.8초 = 8마디)
    m.play("music", pcm(1, 2, 3, 4), loop=True)
    m.read(6)  # 1 2 3 4 1 2 → 반복 한 번 지나 셋째 마디 첫 박
    m.finish("music", bar_frames=2, then=pcm(7))
    assert values(m.read(2)) == [7, 0]  # 이미 마디 첫 박이면 바로 마무리


def test_finish_without_ending_stops_at_the_bar_and_unknown_track_is_ignored():
    m = Mixer(channels=2)
    m.finish("music", bar_frames=4)  # 없는 줄: 아무 일 없음
    m.play("music", pcm(1, 1, 2, 2, 3, 3), loop=True)
    m.read(1)
    m.finish("music", bar_frames=2)
    assert values(m.read(3)) == [2, 2, 0, 0, 0, 0]
    assert not m.busy


def test_new_play_during_finish_replaces_the_ending():
    m = Mixer(channels=1)
    m.play("music", pcm(1, 2), loop=True)
    m.finish("music", bar_frames=4, then=pcm(9))
    m.play("music", pcm(5), loop=True)  # 새 재롱 시작
    assert values(m.read(3)) == [5, 5, 5]
