"""face 테스트: 상태 → 표정·글자 → 도형. 화면 기기와 Pillow 없이 돈다."""

import threading

import pytest

from oled.face import (
    BLACK,
    BLINK_EVERY_S,
    CAR_OFF,
    HEIGHT,
    MAX_LABEL_CHARS,
    NO_BROKER,
    STATE_LOOKS,
    WAITING,
    WIDTH,
    FaceModel,
    Mood,
    is_blinking,
    look_for,
    look_offset,
    make_frame,
)
from voice.announcer import STATE_PHRASES

CAR_NODE_STATES = ["idle", "moving", "arrived", "stopped", "checking"]  # 차 노드가 지금 보내는 상태


def test_known_states():
    assert look_for("moving", True, True).mood is Mood.BUSY
    assert look_for("arrived", True, True).mood is Mood.HAPPY
    assert look_for("stopped", True, True).mood is Mood.SURPRISED
    assert look_for("checking", True, True).ko == "괜찮으세요?"


@pytest.mark.parametrize("state", CAR_NODE_STATES)
def test_car_node_states_have_looks(state):
    assert state in STATE_LOOKS


def test_same_state_names_as_voice():
    # 소리 안내가 아는 상태는 화면도 안다 (상태 이름이 한쪽만 바뀌지 않게)
    assert set(STATE_PHRASES) <= set(STATE_LOOKS)


def test_no_broker_beats_everything():
    assert look_for("moving", False, True) is NO_BROKER
    assert look_for(None, False, False) is NO_BROKER


def test_car_off_beats_state():
    assert look_for("moving", True, False) is CAR_OFF


def test_waiting_before_first_state():
    assert look_for(None, True, None) is WAITING
    assert look_for(None, True, True) is WAITING


def test_unknown_state_shows_name_cut_to_screen():
    look = look_for("x" * 40, True, True)
    assert look.mood is Mood.NORMAL
    assert look.ko == look.en == "x" * MAX_LABEL_CHARS


def test_no_119_wording():
    # 119는 실제로 연락하지 않는다: 화면 글자에도 쓰지 않는다
    for look in STATE_LOOKS.values():
        assert "119" not in look.ko and "119" not in look.en


def test_blinking_timing():
    assert is_blinking(0.0)
    assert is_blinking(BLINK_EVERY_S + 0.1)
    assert not is_blinking(1.0)


def test_look_offset_cycles_left_center_right():
    assert [look_offset(t) for t in (0.0, 1.6, 3.1, 4.6, 6.1)] == [-4, 0, 4, 0, -4]


def test_blink_closes_open_eyes():
    frame = make_frame(STATE_LOOKS["idle"], 0.05)
    assert [s.kind for s in frame.shapes] == ["line", "line"]


def test_happy_eyes_do_not_blink():
    assert make_frame(STATE_LOOKS["arrived"], 0.05) == make_frame(STATE_LOOKS["arrived"], 1.0)


def test_busy_eyes_have_black_lid():
    frame = make_frame(STATE_LOOKS["moving"], 1.0)
    assert any(s.kind == "rect" and s.color == BLACK for s in frame.shapes)


def test_frame_carries_labels():
    frame = make_frame(STATE_LOOKS["stopped"], 1.0)
    assert frame.label(True) == "멈춤"
    assert frame.label(False) == "stopped"


@pytest.mark.parametrize("mood", list(Mood))
@pytest.mark.parametrize("t", [0.05, 1.0, 2.0, 3.5])
def test_shapes_stay_on_screen(mood, t):
    look = next((v for v in [*STATE_LOOKS.values(), NO_BROKER] if v.mood is mood), None)
    assert look is not None, f"{mood} 표정을 쓰는 상태가 없다"
    for shape in make_frame(look, t).shapes:
        xs, ys = shape.xy[0::2], shape.xy[1::2]
        assert min(xs) >= 0 and max(xs) < WIDTH
        assert min(ys) >= 0 and max(ys) < HEIGHT - 16  # 아래 16줄은 글자 자리


def test_model_follows_messages():
    model = FaceModel()
    assert model.look() is NO_BROKER  # 아직 연결 전
    model.on_connected(True)
    assert model.look() is WAITING
    model.on_state("moving")
    assert model.look() is STATE_LOOKS["moving"]
    model.on_connected(False)
    assert model.look() is NO_BROKER
    model.on_connected(True)
    assert model.look() is STATE_LOOKS["moving"]


def test_car_off_forgets_last_state():
    model = FaceModel()
    model.on_connected(True)
    model.on_state("moving")
    model.on_online(False)
    assert model.look() is CAR_OFF
    model.on_online(True)  # 차가 다시 켜져도 옛날 moving을 보여 주지 않는다
    assert model.look() is WAITING


def test_model_is_safe_across_threads():
    model = FaceModel()
    model.on_connected(True)

    def writer():
        for i in range(500):
            model.on_state("moving" if i % 2 else "idle")

    threads = [threading.Thread(target=writer) for _ in range(4)]
    for th in threads:
        th.start()
    for _ in range(500):
        model.frame(1.0)
    for th in threads:
        th.join()
    assert model.look() in (STATE_LOOKS["moving"], STATE_LOOKS["idle"])
