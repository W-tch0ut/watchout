"""face 테스트: 상태 → 표정·글자 → 도형. 화면 기기와 Pillow 없이 돈다."""

import threading

import pytest

from oled import face
from oled.face import (
    BLACK,
    BLINK_EVERY_S,
    CAR_OFF,
    FACE_HEIGHT,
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
    # 2026-12-15 사용자: 찾는·집는 중은 집중한 눈(두리번), 쉬는 중과 움직이는 일은 보통 눈
    for state in ("searching", "grabbing"):
        assert look_for(state, True, True).mood is Mood.BUSY
    for state in ("idle", "moving", "approaching", "following", "delivering"):
        assert look_for(state, True, True).mood is Mood.NORMAL
    assert look_for("hello_watchout", True, True).ko == "hello WatchOut"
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
    assert look_for(None, True, True) is STATE_LOOKS["idle"]  # 차가 켜져 있으면 쉬는 중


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
    frame = make_frame(STATE_LOOKS["searching"], 1.0)
    assert any(s.kind == "rect" and s.color == BLACK for s in frame.shapes)


def test_frame_carries_labels():
    frame = make_frame(STATE_LOOKS["stopped"], 1.0)
    assert frame.label(True) == "멈춤"
    assert frame.label(False) == "stopped"


@pytest.mark.parametrize("mood", list(Mood))
@pytest.mark.parametrize("t", [0.05, 1.0, 2.0, 3.5])
def test_shapes_stay_on_screen(mood, t):
    looks = [
        *STATE_LOOKS.values(),
        *face.REASON_LOOKS.values(),
        NO_BROKER,
        face.HANDOVER,
        face.GOING_HOME,
        face.DRIVING,
    ]
    look = next((v for v in looks if v.mood is mood), None)
    assert look is not None, f"{mood} 표정을 쓰는 상태가 없다"
    dx, dy = face.DRIVE_EYE_DX, face.DRIVE_EYE_DY
    drives = [(0, 0), (-dx, -dy), (dx, dy)]
    frames = [
        make_frame(look, t, 5, drive=d, recording=r, watched=w)
        for d in drives
        for r, w in ((False, False), (True, False), (False, True))
    ]
    for shape in (s for f in frames for s in f.shapes):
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
    assert model.look() is STATE_LOOKS["idle"]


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


def _rects(frame):
    return [shape for shape in frame.shapes if shape.kind == "rect"]


def test_battery_icon_fill():
    look = STATE_LOOKS["stopped"]
    assert _rects(make_frame(look, 0.0)) == []  # 배터리를 모르면 안 그린다
    full = _rects(make_frame(look, 0.0, battery=100))
    assert full[0].xy == face.BATTERY_BOX and full[0].filled is False
    assert full[-1].xy == (110, 2, 121, 5)  # 12칸 다 참
    half = _rects(make_frame(look, 0.0, battery=50))
    assert half[-1].xy == (110, 2, 115, 5)  # 6칸
    empty = _rects(make_frame(look, 0.0, battery=0))
    assert len(empty) == 2  # 몸통·꼭지만


def test_battery_icon_stays_in_top_right_corner():
    for shape in face.battery_shapes(100, 0.0):
        x0, y0, x1, y1 = shape.xy
        assert x0 >= 100 and x1 < face.WIDTH and y1 < face.EYE_Y


def test_low_battery_blinks():
    assert face.battery_shapes(15, 0.5) != []
    assert face.battery_shapes(15, 1.5) == []
    assert face.battery_shapes(50, 1.5) != []  # 넉넉하면 깜빡이지 않음


def test_battery_forgotten_when_stale_or_disconnected():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_battery(64)
    assert model.battery() is None  # MQTT가 끊겨 있으면 믿지 않음
    model.on_connected(True)
    assert model.battery() == 64
    now[0] = face.BATTERY_STALE_S + 1
    assert model.battery() is None


def test_show_swaps_heart_and_notes_on_the_beat():
    look = STATE_LOOKS["show"]
    assert look.ko == "" and look.en == ""  # 글자 없이 표정만
    hearts = make_frame(look, 0.0).shapes
    notes = make_frame(look, face.SHOW_SWAP_S + 0.01).shapes
    assert any(s.kind == "polygon" for s in hearts)  # 하트 아래 세모
    assert not any(s.kind == "polygon" for s in notes)
    assert sum(s.kind == "line" and s.width == 3 for s in notes) == 2  # 웃는 눈 ^ ^
    assert make_frame(look, 2 * face.SHOW_SWAP_S + 0.01).shapes == hearts
    assert abs(face.SHOW_SWAP_S - 4 * 60 / 150) < 1e-9  # 재롱 음악 150BPM 4박 (1마디)


def test_show_shapes_stay_on_screen():
    for t in (0.0, face.SHOW_SWAP_S + 0.01):
        for shape in face.show_shapes(t):
            xs, ys = shape.xy[0::2], shape.xy[1::2]
            assert min(xs) >= 0 and max(xs) < face.WIDTH
            assert min(ys) >= 0 and max(ys) < face.FACE_HEIGHT


def test_docked_shows_arrived_then_idle():
    now = [100.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state(face.DOCKED)
    assert model.look() is STATE_LOOKS["arrived"]  # 잠깐 "도착!"
    now[0] += face.DOCKED_HAPPY_S - 0.1
    assert model.look() is STATE_LOOKS["arrived"]
    now[0] += 0.2
    assert model.look() is STATE_LOOKS["idle"]  # 그다음 쉬는 중
    model.on_state("moving")  # 다시 일하면 그 상태
    assert model.look() is STATE_LOOKS["moving"]


def _handover_model():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state("moving")
    return model, now


def test_handover_asks_after_arm_reaches_out():
    model, now = _handover_model()
    model.on_handover("r1")
    now[0] = face.HANDOVER_ASK_AFTER_S - 0.1
    look = model.look()
    assert look is face.HANDOVER_WAIT  # 아직 뻗는 중: "가는 중" 대신 기다려 주세요
    assert look.ko == "기다려 주세요"
    now[0] = face.HANDOVER_ASK_AFTER_S
    look = model.look()
    assert look is face.HANDOVER
    assert look.ko == "가져가 주세요"
    model.on_state("idle")  # 차 상태가 와도 건네는 동안은 가져가 주세요
    assert model.look() is face.HANDOVER


def test_handover_ends_on_done_stop_or_timeout():
    model, now = _handover_model()
    model.on_handover("r1")
    now[0] = face.HANDOVER_ASK_AFTER_S
    model.on_arm_done("other", "camera_on")  # 다른 명령 답은 무시
    assert model.look() is face.HANDOVER
    model.on_arm_done("r1", "released")
    assert model.look() is STATE_LOOKS["moving"]

    model.on_handover(None)  # id 없이 온 release는 건네기 답(released·holding)으로 끝
    now[0] += face.HANDOVER_ASK_AFTER_S
    model.on_arm_done(None, "camera_on")
    assert model.look() is face.HANDOVER
    model.on_arm_done(None, "holding")
    assert model.look() is not face.HANDOVER

    model.on_handover("r2")
    now[0] += face.HANDOVER_ASK_AFTER_S
    model.on_arm_stop()  # 멈춤: 놓지 않으니 내린다
    assert model.look() is not face.HANDOVER

    model.on_handover("r3")
    now[0] += face.HANDOVER_MAX_S  # 답을 놓쳐도 내린다
    assert model.look() is not face.HANDOVER


def test_connection_problems_come_before_handover():
    model, now = _handover_model()
    model.on_handover("r1")
    now[0] = face.HANDOVER_ASK_AFTER_S
    model.on_connected(False)
    assert model.look() is NO_BROKER


def test_offer_face_bobs_and_stays_on_screen():
    a = make_frame(face.HANDOVER, 0.0)
    b = make_frame(face.HANDOVER, face.HANDOVER_BOB_S)
    assert a.shapes != b.shapes  # 통통 튄다
    for frame in (a, b):
        assert frame.label_ko == "가져가 주세요"
        for shape in frame.shapes:
            xs, ys = shape.xy[0::2], shape.xy[1::2]
            assert min(xs) >= 0 and max(xs) < WIDTH
            assert min(ys) >= 0 and max(ys) < FACE_HEIGHT


# ---------- #308: 멈춘 까닭·집·조종·집기·녹화·보호자·충전 ----------


def _ready_model(clock):
    model = FaceModel(clock=clock)
    model.on_connected(True)
    model.on_online(True)
    return model


def test_reason_shows_for_a_while_then_idle():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state(face.REASON_PREFIX + "beacon_not_found")
    assert model.look() is face.REASON_LOOKS["beacon_not_found"]
    assert model.look().ko == "빛을 못 찾았어요"
    now[0] = face.REASON_SHOW_S - 0.1
    assert model.look() is face.REASON_LOOKS["beacon_not_found"]
    now[0] = face.REASON_SHOW_S + 0.1
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.look() is STATE_LOOKS["idle"]


def test_unknown_reason_falls_back_to_idle():
    model = _ready_model(lambda: 0.0)
    model.on_state(face.REASON_PREFIX + "something_new")
    assert model.look() is STATE_LOOKS["idle"]


def test_estop_has_x_eyes():
    look = face.REASON_LOOKS["estop"]
    assert look.mood is Mood.ESTOP and look.ko == "강제 정지"
    shapes = make_frame(look, 0.05).shapes  # 깜빡일 때도 X 눈 그대로
    assert len(shapes) == 4 and all(s.kind == "line" for s in shapes)


def test_every_stop_reason_has_a_look_except_fall_check():
    from demo.protocol import STOP_REASONS

    for reason in STOP_REASONS:
        if reason == "fall_check":
            continue  # 낙상 확인은 checking 표정 그대로
        assert reason in face.REASON_LOOKS, reason


def test_going_home_and_driving_states():
    model = _ready_model(lambda: 0.0)
    model.on_state(face.HOME_STATE)
    assert model.look() is face.GOING_HOME
    frame = model.frame(1.0)
    assert frame.label_ko == "집에 가는 중"
    assert any(s.kind == "polygon" for s in frame.shapes)  # 집 지붕
    model.on_state(face.DRIVING_STATE)
    assert model.look() is face.DRIVING


def test_driving_eyes_lean_toward_the_stick():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state(face.DRIVING_STATE)
    centre = model.frame(1.0).shapes[0].xy

    model.on_drive(0.2, 0.1, 0.0)  # 앞 + 왼쪽
    left_up = model.frame(1.0).shapes[0].xy
    assert left_up[0] == centre[0] - face.DRIVE_EYE_DX
    assert left_up[1] == centre[1] - face.DRIVE_EYE_DY

    model.on_drive(-0.1, 0.0, -0.5)  # 뒤 + 오른쪽 돌기
    right_down = model.frame(1.0).shapes[0].xy
    assert right_down[0] == centre[0] + face.DRIVE_EYE_DX
    assert right_down[1] == centre[1] + face.DRIVE_EYE_DY

    now[0] += face.DRIVE_FRESH_S + 0.1  # 손을 뗐다: 가운데로
    assert model.frame(1.0).shapes[0].xy == centre


def test_grab_shows_busy_until_arm_answers():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state("idle")
    model.on_grab("g1")
    assert model.look() is face.GRABBING
    model.on_arm_done("dashboard", "camera_on")  # 상황판 답은 무시
    assert model.look() is face.GRABBING
    model.on_arm_done("g1", "failed")
    assert model.look() is STATE_LOOKS["idle"]

    model.on_grab(None)
    model.on_arm_done(None, "picked")
    assert model.look() is STATE_LOOKS["idle"]

    model.on_grab("g2")
    now[0] = face.GRAB_MAX_S + 1
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.look() is STATE_LOOKS["idle"]  # 답을 놓쳐도 내린다


def test_camera_after_fall_is_recording_then_guardian_watching():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state("checking")
    model.on_fall()
    now[0] = 1.0
    before = model.frame(0.2)
    model.on_camera(True)
    frame = model.frame(0.2)
    assert frame.label_ko == "괜찮으세요?"  # 녹화는 글자를 바꾸지 않는다
    assert frame == before  # 녹화 ●는 뺐다 (2026-12-17 사용자): 표정 그대로

    now[0] = face.RECORD_MAX_S + 1  # 녹화 끝났는데 카메라가 켜져 있다 → 보호자가 보는 중
    model.on_state("idle")
    frame = model.frame(0.2)
    assert frame.label_ko == "보호자가 보는 중"
    assert not any(s.xy == (4, 1, 11, 8) for s in frame.shapes)

    model.on_camera(False)
    now[0] += face.IDLE_HOLD_S  # 낙상 확인 뒤 잠깐은 앞 모습, 그다음 쉬는 중
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.frame(0.2).label_ko == "쉬는 중"


def test_camera_without_fall_is_guardian_watching():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state("idle")
    model.on_camera(True)
    assert model.frame(1.0).label_ko == "보호자가 보는 중"
    now[0] = face.WATCH_MAX_S + 1  # 끄기를 놓쳤다
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.frame(1.0).label_ko == "쉬는 중"


def test_charge_me_only_when_idle_and_low():
    model = _ready_model(lambda: 0.0)
    model.on_state("idle")
    model.on_battery(face.BATTERY_CHARGE + 1)
    assert model.look() is STATE_LOOKS["idle"]
    model.on_battery(face.BATTERY_CHARGE)
    assert model.look() is face.CHARGE
    model.on_state("moving")  # 일하는 중에는 하던 일을 보인다 (배터리 그림은 깜빡임)
    assert model.look() is STATE_LOOKS["moving"]


def test_handover_face_has_no_arrow():
    for t in (0.2, 0.7):
        shapes = make_frame(face.HANDOVER, t).shapes
        assert all(s.kind == "line" for s in shapes)  # 눈 두 개뿐, ▼ 없음 (2026-12-16 사용자)


# ---------- 일하던 중 잠깐 온 idle 가리기 (2026-12-16 사용자) ----------


def test_short_idle_while_working_keeps_previous_face():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state("moving")
    now[0] = 1.0
    model.on_state("idle")  # 잠깐 섬
    assert model.look() is STATE_LOOKS["moving"]
    now[0] = 1.0 + face.IDLE_HOLD_S - 0.1
    model.on_state("idle")  # 또 와도 처음 쉰 때부터 센다
    assert model.look() is STATE_LOOKS["moving"]
    now[0] = 1.0 + face.IDLE_HOLD_S + 0.1
    assert model.look() is STATE_LOOKS["idle"]  # 오래 쉬면 쉬는 중


def test_next_work_before_hold_ends_never_shows_idle():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_state("searching")
    for step in range(5):
        now[0] += 2.0
        model.on_state("idle")
        assert model.look() is STATE_LOOKS["searching"]
        now[0] += 2.0
        model.on_state("searching")
        assert model.look() is STATE_LOOKS["searching"], step


def test_stop_command_shows_idle_at_once():
    model = _ready_model(lambda: 0.0)
    model.on_state("moving")
    model.on_command("stop")
    model.on_state("idle")
    assert model.look() is STATE_LOOKS["idle"]


def test_reason_and_docked_are_not_hidden():
    model = _ready_model(lambda: 0.0)
    model.on_state("moving")
    model.on_state(face.REASON_PREFIX + "obstacle")
    assert model.look() is face.REASON_LOOKS["obstacle"]
    model.on_state("idle")  # 까닭 뒤의 idle은 가리지 않는다
    assert model.look() is STATE_LOOKS["idle"]


def test_fetch_hides_idle_until_handover_done():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_command("grab")  # 폰 🐶 물어와
    model.on_state("idle")  # 차 노드가 grab을 거절하며 보내는 idle (busy 기억 없음: 쉬는 중)
    assert model.look() is STATE_LOOKS["idle"]
    model.on_state("searching")
    now[0] = 30.0
    model.on_state("idle")
    now[0] = 60.0  # IDLE_HOLD_S보다 오래 서 있어도 물어와 중이면 가린다
    assert model.look() is STATE_LOOKS["searching"]
    model.on_state("arrived")
    model.on_state("idle")
    model.on_handover("r1")
    now[0] = 65.0  # 건네기 10초 전: 팔이 뻗는 중
    assert model.look() is face.HANDOVER_WAIT
    now[0] = 71.0
    assert model.look() is face.HANDOVER
    model.on_arm_done("r1", "released")
    assert model.look() is STATE_LOOKS["arrived"]  # 끝난 뒤 잠깐 앞 모습
    now[0] = 71.0 + face.IDLE_HOLD_S + 0.1
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.look() is STATE_LOOKS["idle"]


def test_fetch_gives_up_after_max_time():
    now = [0.0]
    model = _ready_model(lambda: now[0])
    model.on_command("grab")
    model.on_state("moving")
    model.on_state("idle")
    now[0] = face.FETCH_MAX_S + 1
    model.on_arm_alive()  # 팔 서비스는 켜져 있다 (꺼짐은 따로 시험)
    assert model.look() is STATE_LOOKS["idle"]


def test_arm_off_after_silence_only_when_idle():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state("idle")
    now[0] = face.ARM_SILENT_S - 0.1
    assert model.look() is STATE_LOOKS["idle"]  # 붙은 직후: 아직 모름
    now[0] = face.ARM_SILENT_S + 0.1
    assert model.look() is face.ARM_OFF  # 붙은 뒤 한 번도 못 들음
    assert model.arm_off()
    model.on_arm_alive()  # ready 한 번
    assert model.look() is STATE_LOOKS["idle"]
    now[0] += face.ARM_SILENT_S + 0.1  # 다시 조용함
    assert model.look() is face.ARM_OFF
    model.on_state("moving")
    assert model.look() is STATE_LOOKS["moving"]  # 일하는 중 표정은 가리지 않는다


def test_arm_off_waits_after_reconnect_and_charge_comes_first():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state("idle")
    now[0] = 100.0
    assert model.look() is face.ARM_OFF
    model.on_connected(False)
    model.on_connected(True)  # 다시 붙음: 붙은 때부터 다시 센다
    model.on_online(True)
    assert model.look() is STATE_LOOKS["idle"]
    assert not model.arm_off()
    model.on_battery(face.BATTERY_CHARGE)
    now[0] += face.ARM_SILENT_S + 1
    assert model.look() is face.CHARGE  # 배터리가 먼저


def test_arm_usb_unplugged_is_arm_off_even_with_ready():
    now = [0.0]
    model = FaceModel(clock=lambda: now[0])
    model.on_connected(True)
    model.on_online(True)
    model.on_state("idle")
    model.on_arm_alive()  # 팔 서비스는 ready를 보내는 중
    model.on_arm_usb(True)
    assert model.look() is STATE_LOOKS["idle"]
    model.on_arm_usb(False)  # USB를 뽑음: 바로 꺼짐 (기다리지 않음)
    assert model.look() is face.ARM_OFF
    model.on_arm_usb(None)  # 볼 수 없으면 팔 소식으로만 판단
    assert model.look() is STATE_LOOKS["idle"]
    model.on_arm_usb(True)
    model.on_state("moving")
    model.on_arm_usb(False)
    assert model.look() is STATE_LOOKS["moving"]  # 일하는 중 표정은 그대로


def test_arm_off_also_while_waiting_for_car_state():
    model = FaceModel(clock=lambda: 0.0)
    model.on_connected(True)  # 차 online 소식도 상태도 아직 못 받음
    assert model.look() is face.WAITING
    model.on_arm_usb(False)
    assert model.look() is face.ARM_OFF
