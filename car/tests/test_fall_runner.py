"""fall_runner 테스트 (#46). 팔·차·카메라 대신 시간을 흉내 내는 가짜 세계를 쓴다."""

from car.fall_flow import FallFlowConfig
from car.fall_judge import PoseObservation
from car.fall_runner import FallPorts, run_fall_track, run_pose_fall
from car.object_search import SearchConfig
from car.obstacle_sensor import ObstacleReading

DOCKED = FallFlowConfig(scan=SearchConfig(near_tilt_deg=-15.0, far_tilt_deg=0.0, car_turns=0))
FRAME_S = 0.1


def lying(u=320.0):
    return PoseObservation(0.6, (u - 150, 300, u + 150, 360), None, 0.0)


def end_on(u=320.0):
    """발이 차 쪽인 누운 사람 (서 있음도 누움도 아닌 짧은 덩어리)."""
    return PoseObservation(0.4, (u - 75, 200, u + 75, 325), None, 0.0)


class World:
    """가짜 차. see(world)가 지금 손목 화면에 보이는 사람들을 돌려준다."""

    def __init__(self, see, ahead=0.9, held=False):
        self.see = see
        self.t = 0.0
        self.last_frame = -1.0
        self.pan = 0.0
        self.heading = 0.0
        self.moves = []
        self.arm_cmds = []
        self.ahead = ahead
        self.held_flag = held
        self.logs = []
        self.recheck = False

    def ports(self):
        return FallPorts(
            arm=self._arm,
            turn=self._turn,
            velocity=self._velocity,
            halt=lambda: None,
            reading=self._reading,
            people=self._people,
            photo=lambda: b"jpeg",
            held=lambda: self.held_flag,
            now=lambda: self.t,
            sleep=self._sleep,
            log=self.logs.append,
        )

    def _arm(self, cmd, timeout):
        self.arm_cmds.append(cmd)
        if cmd.get("cmd") == "pan":
            self.pan = cmd["pan_deg"]
        if (
            cmd.get("name") == "high_wide"
            and self.heading == 0
            and any("recheck toward" in m for m in self.logs)
        ):
            self.recheck = True
        self.t += 0.5
        return True

    def _turn(self, deg):
        self.heading += deg
        self.moves.append(("turn", round(deg, 1)))
        self.t += 1.0
        return True

    def _velocity(self, vx, vy, wz):
        self.moves.append(("vel", vx, vy))
        return True

    def _reading(self):
        return ObstacleReading(self.t, None, self.ahead, None, 0.05)

    def _people(self):
        if self.t - self.last_frame < FRAME_S:
            return None
        self.last_frame = self.t
        return self.t, [
            PoseObservation(p.score, p.box, p.keypoints, self.t) for p in self.see(self)
        ]

    def _sleep(self, s):
        self.t += s

    def folded(self):
        return {"cmd": "pose", "name": "fold"} in self.arm_cmds


def test_lying_person_in_front_is_confirmed_and_arm_stays_up():
    world = World(lambda w: [lying()])

    result = run_pose_fall(world.ports(), DOCKED)

    assert result.confirmed and result.checked
    assert result.photo_jpeg == b"jpeg"
    assert not world.folded()


def test_nobody_at_home_is_not_found_and_folds():
    world = World(lambda w: [])

    result = run_pose_fall(world.ports(), DOCKED)

    assert not result.confirmed
    assert result.checked  # 다 둘러봤는데 없음 = 판단한 것
    assert result.reason == "not_found"
    assert world.folded()
    assert not any(m[0] == "turn" for m in world.moves)  # 집: 차는 돌지 않음


def test_end_on_person_is_confirmed_from_the_side():
    def see(w):
        if not w.recheck:
            return [end_on(u=320)] if w.pan == 30.0 else []
        # 다시 보기: 옆걸음한 뒤에는 몸이 길게 보임
        sidestepped = any(m[0] == "vel" and m[2] != 0 for m in w.moves)
        return [lying()] if sidestepped else [end_on()]

    world = World(see)
    result = run_pose_fall(world.ports(), DOCKED)

    assert result.confirmed
    assert result.reason == "recheck_confirmed"
    assert not world.folded()


def test_ghost_seen_only_from_afar_is_a_false_alarm():
    world = World(lambda w: [end_on(u=320)] if (w.pan == -60.0 and not w.recheck) else [])

    result = run_pose_fall(world.ports(), DOCKED)

    assert not result.confirmed
    assert result.checked  # 착각이면 원래 결과(못 찾음)
    assert result.reason == "false_alarm_not_found"
    assert world.folded()


def test_stopped_car_does_not_turn_or_drive():
    world = World(lambda w: [lying(u=60)] if w.pan == 60.0 else [], held=True)

    run_pose_fall(world.ports(), DOCKED)

    assert not any(m[0] in ("turn", "vel") for m in world.moves)


def test_track_moves_pan_toward_person_and_stops_when_told():
    world = World(lambda w: [lying(u=40)])
    ports = world.ports()

    run_fall_track(ports, should_end=lambda: world.t > 5.0)

    pans = [c["pan_deg"] for c in world.arm_cmds if c["cmd"] == "pan"]
    assert pans and pans[0] == 5.0  # 왼쪽에 있으니 받침을 왼쪽(+)으로 5°씩
    assert all(b > a for a, b in zip(pans, pans[1:], strict=False))
    assert not any(m[0] in ("turn", "vel") for m in world.moves)  # 차는 안 움직임


def test_recheck_does_not_drive_blind_without_depth():
    from car.fall_runner import _drive_to

    world = World(lambda w: [])
    world._reading = lambda: None
    ahead = _drive_to(world.ports(), 1.0, 2.5)

    assert ahead is None
    assert all(m[1] == 0.0 for m in world.moves if m[0] == "vel")


def test_fall_message_says_unchecked_not_no():
    from car.fall_check import MSG_CONFIRMED, MSG_NOT_FALLEN, MSG_UNCHECKED
    from car.fall_runner import FallRunResult, fall_message

    assert fall_message(FallRunResult(True, True, "confirmed")) == MSG_CONFIRMED
    assert fall_message(FallRunResult(False, False, "not_seen")) == MSG_UNCHECKED
    assert fall_message(FallRunResult(False, True, "not_found")) == MSG_NOT_FALLEN
