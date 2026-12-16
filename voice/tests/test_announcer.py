"""announcer 테스트: 명령·상태 → 안내 문장, 반복·간격 규칙."""

from voice.announcer import COMMAND_PHRASES, STATE_PHRASES, Announcer, all_phrases


class FakeSpeaker:
    def __init__(self):
        self.said = []
        self.music_calls = []

    def music(self, on, *, ending=False):
        self.music_calls.append(on)
        self.endings = [*getattr(self, "endings", []), ending]

    def say(self, phrase):
        self.said.append(phrase.text)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make():
    speaker, clock = FakeSpeaker(), FakeClock()
    return Announcer(speaker, clock, min_interval_s=3.0), speaker, clock


def test_state_phrases():
    announcer, speaker, _ = make()
    announcer.on_state("moving")
    assert speaker.said == ["움직이는 중입니다"]


def test_only_states_the_car_sends_are_announced():
    # 차 노드가 보내는 상태: idle(소리 없음)·moving·arrived·stopped·checking (#220), show (#252)
    assert set(STATE_PHRASES) == {"moving", "arrived", "stopped", "checking"}


def test_states_the_car_never_sends_are_silent():
    # 예전에 미리 넣어 둔 이름들. 팔 상태(grabbing 등)는 arm/status 토픽이라 여기로 오지 않는다
    announcer, speaker, _ = make()
    old_names = ("approaching", "searching", "following", "grabbing", "delivering")
    for state in (*old_names, "not_found", "alert_sent"):
        assert announcer.on_state(state) is None
    assert speaker.said == []


def test_same_state_is_said_once():
    announcer, speaker, clock = make()
    announcer.on_state("moving")
    clock.now = 10
    announcer.on_state("moving")
    assert speaker.said == ["움직이는 중입니다"]


def test_too_soon_is_skipped():
    # moving → idle → moving 이 3초 안이면 두 번째 출발은 건너뛰고, 3초 뒤면 말한다
    announcer, speaker, clock = make()
    announcer.on_state("moving")
    clock.now = 1
    announcer.on_state("idle")
    assert announcer.on_state("moving") is None
    clock.now = 4
    announcer.on_state("idle")
    announcer.on_state("moving")
    assert speaker.said == ["움직이는 중입니다", "움직이는 중입니다"]


def test_urgent_state_is_always_said():
    announcer, speaker, clock = make()
    announcer.on_state("moving")
    clock.now = 0.5
    announcer.on_state("stopped")
    announcer.on_state("stopped")
    assert speaker.said == ["움직이는 중입니다", "멈췄습니다", "멈췄습니다"]


def test_arrival_right_after_start_is_said():
    # 실제 차는 막힌 지 1초면 도착으로 본다. 출발 소리 3초 안에 와도 도착은 알린다.
    announcer, speaker, clock = make()
    announcer.on_state("moving")
    clock.now = 1.5
    announcer.on_state("arrived")
    assert speaker.said == ["움직이는 중입니다", "도착했습니다"]


def test_command_reply():
    announcer, speaker, _ = make()
    announcer.on_command({"cmd": "grab", "target": "phone"})
    assert speaker.said == ["가져올게요"]


def test_stop_reply_is_urgent():
    assert COMMAND_PHRASES["stop"].urgent


def test_strafe_and_go_home_replies():
    # #122 옆걸음, 집 가기도 받았다고 대답한다 (#220)
    announcer, speaker, _ = make()
    announcer.on_command({"cmd": "strafe", "dist_cm": 10})
    announcer.on_command({"cmd": "go_home"})
    assert speaker.said == ["비킬게요", "집에 갈게요"]


def test_joystick_drive_is_silent():
    # 조이스틱은 손을 대고 있는 동안 0.15초마다 drive를 보낸다. 매번 울리면 1초에 7번 (#205, #220)
    announcer, speaker, _ = make()
    for _ in range(7):
        assert announcer.on_command({"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0}) is None
    assert speaker.said == []


def test_joystick_is_silent_moving_and_stopping():
    # 조이스틱은 움직일 때도 멈출 때도 소리 없음 (사용자 결정, 2026-12-10)
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0})
    announcer.on_state("moving")  # 차: "조종 중"
    clock.now = 0.5
    announcer.on_state("stopped")  # 앞이 막혀 섬
    clock.now = 1.0
    announcer.on_command({"cmd": "stop", "source": "button"})  # 손을 뗌
    clock.now = 1.1
    announcer.on_state("idle")
    assert speaker.said == []


def test_after_joystick_other_commands_beep_again():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0})
    clock.now = 0.5
    announcer.on_command({"cmd": "approach", "target": "user"})  # 📣 이리 와
    announcer.on_state("moving")  # "갈게요"가 대신함
    assert speaker.said == ["갈게요"]
    clock.now = 10.0
    announcer.on_command({"cmd": "stop", "source": "button"})  # 조이스틱과 상관없는 ✋ 멈춰
    assert speaker.said[-1] == "멈출게요"


def test_fall_check_beeps_even_right_after_joystick():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0})
    clock.now = 0.3
    announcer.on_state("checking")
    assert speaker.said == ["괜찮으세요? 상태를 확인하고 있어요"]


def test_muted_says_nothing():
    announcer, speaker, _ = make()
    announcer.muted = True
    assert announcer.on_command({"cmd": "approach", "target": "user"}) is None
    assert announcer.on_state("arrived") is None
    announcer.muted = False
    announcer.on_state("moving")
    assert speaker.said == ["움직이는 중입니다"]


def test_unknown_command_is_silent():
    announcer, speaker, _ = make()
    assert announcer.on_command({"cmd": "dance"}) is None
    assert announcer.on_command({}) is None
    assert speaker.said == []


def test_moving_right_after_command_reply_is_covered_by_reply():
    # 📣 이리 와: "갈게요" 소리가 출발을 알렸으니 바로 뒤 출발 소리는 내지 않는다(짧게)
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "approach", "target": "user"})
    clock.now = 0.2
    assert announcer.on_state("moving") is None
    assert speaker.said == ["갈게요"]
    clock.now = 4.0
    announcer.on_state("arrived")  # 도착은 그대로 낸다
    assert speaker.said == ["갈게요", "도착했습니다"]


def test_result_states_right_after_reply_are_said():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "move", "dist_cm": 10})
    clock.now = 0.3
    announcer.on_state("stopped")
    assert speaker.said == ["움직일게요", "멈췄습니다"]


def test_moving_long_after_reply_is_said():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "approach", "target": "user"})
    clock.now = 2.5
    announcer.on_state("moving")
    assert speaker.said == ["갈게요", "움직이는 중입니다"]


def test_reply_covers_only_one_moving():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "approach", "target": "user"})
    clock.now = 0.2
    announcer.on_state("moving")  # 대신함
    clock.now = 0.5
    announcer.on_state("idle")
    clock.now = 1.0
    announcer.on_state("moving")  # 이미 한 번 대신했으므로 간격 규칙만 따른다(3초 안이라 조용)
    clock.now = 5.0
    announcer.on_state("idle")
    announcer.on_state("moving")
    assert speaker.said == ["갈게요", "움직이는 중입니다"]


def test_stop_reply_does_not_cover_moving():
    announcer, speaker, clock = make()
    announcer.on_command({"cmd": "stop"})
    clock.now = 0.5
    announcer.on_state("moving")
    assert speaker.said == ["멈출게요", "움직이는 중입니다"]


def test_unknown_state_is_silent():
    announcer, speaker, _ = make()
    assert announcer.on_state("idle") is None
    assert speaker.said == []


def test_silent_state_in_between_lets_same_state_be_said_again():
    # 실제 차: moving → idle(도착) → moving(다시 출발). 두 번째 출발도 알려야 한다.
    announcer, speaker, clock = make()
    announcer.on_state("moving")
    clock.now = 10
    announcer.on_state("idle")
    clock.now = 20
    announcer.on_state("moving")
    assert speaker.said == ["움직이는 중입니다", "움직이는 중입니다"]


def test_phrase_ids_are_unique():
    ids = [p.id for p in all_phrases()]
    assert len(ids) == len(set(ids))


def test_no_real_119_announcement():
    # 119는 실제로 연락하지 않는다
    assert all("119" not in p.text for p in all_phrases())


def test_show_makes_no_effect_sound_only_music():
    # 재롱잔치 (#252): 효과음은 빼고 음악만 (2026-12-11 사용자 결정)
    announcer, speaker, clock = make()
    for t in (0.0, 1.0, 2.0):
        clock.now = t
        assert announcer.on_state("show") is None
    assert speaker.said == []
    assert speaker.music_calls == [True]


def test_show_command_itself_is_silent_and_car_status_makes_the_sound():
    # 명령만으로는 소리를 내지 않는다: 차가 실제로 시작해 show를 보내야 난다 (거절되면 조용)
    announcer, speaker, _ = make()
    assert announcer.on_command({"cmd": "show", "name": "dance"}) is None
    assert speaker.said == []


def test_show_is_silent_when_muted():
    announcer, speaker, _ = make()
    announcer.muted = True
    assert announcer.on_state("show") is None
    assert speaker.said == []


def test_show_music_starts_once_and_stops_when_show_ends():
    # 재롱 음악 (#252): 첫 show에 한 번 켜고, 신호마다 다시 켜지 않고, 끝(idle)에 끈다
    announcer, speaker, clock = make()
    for t in (0.0, 1.0, 2.0):
        clock.now = t
        announcer.on_state("show")
    assert speaker.music_calls == [True]
    announcer.on_state("idle")
    assert speaker.music_calls == [True, False]
    announcer.on_state("moving")  # 이미 꺼져 있으면 또 끄지 않는다
    assert speaker.music_calls == [True, False]


def test_stop_command_stops_the_music_right_away():
    announcer, speaker, _ = make()
    announcer.on_state("show")
    announcer.on_command({"cmd": "stop"})
    assert speaker.music_calls == [True, False]


def test_mute_stops_music_and_no_music_while_muted():
    announcer, speaker, _ = make()
    announcer.on_state("show")
    announcer.muted = True
    assert speaker.music_calls == [True, False]
    announcer.on_state("show")
    assert speaker.music_calls == [True, False]


def test_show_end_finishes_the_music_but_stop_and_mute_cut_it():
    # 2026-12-15 사용자: 끝날 때 뚝 끊기지 않게. 재롱이 끝난 상태면 박자에 맞춰 마무리,
    # 멈춤 명령·🔇은 지금처럼 바로 끈다
    announcer, speaker, _ = make()
    announcer.on_state("show")
    announcer.on_state("idle")
    announcer.on_state("show")
    announcer.on_command({"cmd": "stop"})
    announcer.on_state("show")
    announcer.muted = True
    assert speaker.music_calls == [True, False, True, False, True, False]
    assert speaker.endings == [False, True, False, False, False, False]
