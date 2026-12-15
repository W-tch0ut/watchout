"""낙상 신호 → 카메라로 찾고 확인하기를 실제로 돌린다 (#46, 차 노드 --vision pose).

판단 순서는 다른 모듈이 정하고, 여기서는 그 순서대로 실제 일을 시킨다.
1. 둘러보기·다가가기·다시 확인 (fall_flow + fall_approach)
2. 확정 못 했는데 후보가 있거나 다시 확인에서 사람을 못 봤으면 가까이·옆에서 다시 보기
   (fall_recheck)
3. 확정이면 팔을 접지 않고 든 채 둔다. 따라 보기(run_fall_track)는 결과를 폰에 보낸 뒤 따로 돈다.

차 노드는 기본 일(팔 명령 하나, 자이로로 돌기, 팔 든 채 속도, 장애물 거리, 손목 사진 속 사람들,
작은 사진)만 FallPorts로 준다. 그래서 차 없이 가짜로 테스트한다.

멈춤: 멈춤이 오면(hold) 차는 더 움직이지 않고 그 자리에서 보기만 한다 (CLAUDE.md 강제 정지 규칙).
확정은 카메라 자세 판단으로만 한다. 영상·사진은 저장하지 않고, 사진은 확정일 때만 돌려준다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from car.fall_approach import FallApproach
from car.fall_check import MSG_CONFIRMED, MSG_NOT_FALLEN, MSG_UNCHECKED
from car.fall_flow import FallFlow, FallFlowConfig, FallFlowResult, FallStage, pick_person
from car.fall_judge import FallJudge, PoseObservation, Posture
from car.fall_recheck import (
    Look,
    Outcome,
    RecheckConfig,
    RecheckPorts,
    Room,
    Seen,
    run_fall_recheck,
)
from car.fall_track import TrackConfig, track_step
from car.object_search import SEARCH_POSE, Action, ActionKind
from car.obstacle_sensor import ObstacleReading

ARM_TIMEOUTS_S = {"pose": 30.0, "pan": 30.0, "tilt": 20.0}  # 팔 서비스 최대 시간과 같음
CONTROL_PERIOD_S = 0.1
FRAME_POLL_S = 0.03
# 손목 사진이 이만큼 안 오면 "사람 없음"으로 판단을 이어 간다 (카메라가 죽어도 흐름이 끝나게).
NO_FRAME_TICK_S = 0.2
DRIVE_MPS = 0.15
STRAFE_MPS = 0.10  # 팔 든 채 옆걸음 (이리 와 #208과 같음)
BACK_MPS = 0.05
OBSTACLE_STOP_M = 0.40
# 거리 값이 이보다 오래되면 없는 것으로 본다 (StopPolicy와 같은 0.5초).
# 없으면 보지 않고 가지 않는다.
READING_MAX_AGE_S = 0.5
NO_READING_GIVE_UP_S = 1.0
LOOK_DOWN_DEG = -15.0
IMAGE_SIZE = (640, 480)  # 손목 카메라 high_wide 가로 화면


@dataclass
class FallPorts:
    """차 노드가 채우는 기본 일. 실패·멈춤이면 False."""

    arm: Callable[[dict, float], bool]
    """팔 명령 하나를 보내고 끝 답(pose_ok)을 기다린다."""
    turn: Callable[[float], bool]
    """제자리 회전 (왼쪽 +, 도). 자이로로 잰 각도."""
    velocity: Callable[[float, float, float], bool]
    """팔 든 채 속도 (앞 +, 왼쪽 +, 왼쪽 돌기 +). 멈춤이 끼어들었으면 False."""
    halt: Callable[[], None]
    """속도 보내기를 끝낸다 (0)."""
    reading: Callable[[], ObstacleReading | None]
    """팔 든 채 장애물 거리 (55cm까지)."""
    people: Callable[[], tuple[float, list[PoseObservation]] | None]
    """새로 온 손목 사진 속 사람들 (사진 시각, 사람들). 새 사진이 없으면 None."""
    photo: Callable[[], bytes | None]
    """지금 손목 사진을 작은 JPEG로 (확정 때만 부른다)."""
    held: Callable[[], bool]
    """멈춤을 받았나. 받았으면 차는 더 움직이지 않는다."""
    now: Callable[[], float]
    sleep: Callable[[float], None]
    log: Callable[[str], None]


@dataclass(frozen=True)
class FallRunResult:
    confirmed: bool
    checked: bool
    """False면 카메라로 판단하지 못함 → 폰이 "확인 못 한 낙상 의심"으로 알린다 (#257)."""
    reason: str
    moving: bool | None = None
    photo_jpeg: bytes | None = None


class _Eyes:
    """손목 사진에서 같은 사람 하나를 고른다 (fall_flow.pick_person)."""

    def __init__(self, ports: FallPorts) -> None:
        self._ports = ports
        self._box: tuple[float, float, float, float] | None = None
        self._last_frame = ports.now()

    def forget(self) -> None:
        self._box = None

    def next(self) -> tuple[bool, PoseObservation | None]:
        """(새 사진이 있었나, 고른 사람). 사진이 한동안 없으면 (True, None)."""
        frame = self._ports.people()
        now = self._ports.now()
        if frame is None:
            if now - self._last_frame >= NO_FRAME_TICK_S:
                self._last_frame = now
                return True, None
            return False, None
        self._last_frame = now
        _, people = frame
        person = pick_person(people, self._box)
        if person is not None:
            self._box = person.box
        return True, person


def run_pose_fall(
    ports: FallPorts,
    config: FallFlowConfig | None = None,
    recheck: RecheckConfig | None = None,
) -> FallRunResult:
    """둘러보기부터 다시 보기까지. 확정이면 팔을 든 채 두고, 아니면 접는다."""
    config = config or FallFlowConfig()
    eyes = _Eyes(ports)
    flow = FallFlow(config)
    flow.start(ports.now())
    while flow.stage not in (FallStage.DONE, FallStage.STOPPED):
        action = flow.next_action()
        if action is not None:
            _do(action, ports, eyes, config)
            eyes.forget()
            flow.action_done(ports.now())
            continue
        fresh, person = eyes.next()
        if not fresh:
            ports.sleep(FRAME_POLL_S)
            continue
        before = flow.stage
        flow.update(person, ports.now())
        if flow.stage is not before:
            ports.log(f"fall flow: {before.value} → {flow.stage.value}")
    result = flow.result or FallFlowResult(False, "stopped")
    ports.log(f"fall flow result: {result}")

    if result.confirmed:
        return _confirmed(ports, result.moving, "confirmed")
    bearing = _recheck_bearing(result)
    if bearing is not None:
        ports.log(f"fall recheck toward {bearing:+.0f}° ({result.reason})")
        ports.arm({"cmd": "pose", "name": SEARCH_POSE}, ARM_TIMEOUTS_S["pose"])
        ports.arm({"cmd": "pan", "pan_deg": 0.0}, ARM_TIMEOUTS_S["pan"])
        outcome = run_fall_recheck(bearing, _recheck_ports(ports, config), recheck)
        ports.log(f"fall recheck: {outcome}")
        if outcome.outcome is Outcome.CONFIRMED:
            return _confirmed(ports, outcome.moving, "recheck_confirmed")
        _fold(ports)
        if outcome.outcome is Outcome.NOT_FALLEN:
            return FallRunResult(False, True, "recheck_not_fallen")
        if outcome.outcome is Outcome.FALSE_ALARM:
            # 후보가 착각: 원래 결과대로. 다시 확인에서 못 본 것(not_seen)은 여전히 모름
            checked = result.reason != "not_seen"
            return FallRunResult(False, checked, f"false_alarm_{result.reason}")
        return FallRunResult(False, False, "recheck_unchecked")
    _fold(ports)
    checked = result.reason in ("not_found", "not_fallen")
    return FallRunResult(False, checked, result.reason)


def fall_message(result: FallRunResult) -> str:
    """폰에 보일 한 줄 (fall/result의 msg)."""
    if result.confirmed:
        return MSG_CONFIRMED
    if not result.checked:
        return MSG_UNCHECKED
    return MSG_NOT_FALLEN


def _recheck_bearing(result: FallFlowResult) -> float | None:
    if result.reason == "not_found" and result.candidate_deg is not None:
        return result.candidate_deg
    if result.reason == "not_seen":
        return 0.0  # 이미 그쪽을 보고 있다
    return None


def _confirmed(ports: FallPorts, moving: bool | None, reason: str) -> FallRunResult:
    # 팔은 접지 않는다: 보호자 실시간·출동 영상이 손목 카메라 (2026-12-15 사용자 결정)
    return FallRunResult(True, True, reason, moving=moving, photo_jpeg=ports.photo())


def _fold(ports: FallPorts) -> None:
    ports.arm({"cmd": "pose", "name": "fold"}, ARM_TIMEOUTS_S["pose"])


def _do(action: Action, ports: FallPorts, eyes: _Eyes, config: FallFlowConfig) -> bool:
    kind = action.kind
    if kind is ActionKind.ARM_POSE:
        return ports.arm({"cmd": "pose", "name": action.value}, ARM_TIMEOUTS_S["pose"])
    if kind is ActionKind.ARM_PAN:
        return ports.arm({"cmd": "pan", "pan_deg": action.value}, ARM_TIMEOUTS_S["pan"])
    if kind is ActionKind.ARM_TILT:
        return ports.arm({"cmd": "tilt", "deg": action.value}, ARM_TIMEOUTS_S["tilt"])
    if kind is ActionKind.ARM_FOLD:
        return ports.arm({"cmd": "pose", "name": "fold"}, ARM_TIMEOUTS_S["pose"])
    if kind is ActionKind.CAR_TURN:
        if ports.held():
            ports.log("fall flow: stopped → look from here (no turn)")
            return False
        return ports.turn(float(action.value))
    if kind is ActionKind.CAR_APPROACH_WATCHING:
        return _approach_watching(ports, eyes)
    ports.log(f"fall flow: unknown action {action}")
    return False


def _approach_watching(ports: FallPorts, eyes: _Eyes) -> bool:
    """팔 든 채 손목 카메라로 보며 사람 앞 1m까지 (fall_approach)."""
    if ports.held():
        ports.log("fall approach: stopped → look from here")
        return False
    approach = FallApproach()
    approach.start(ports.now())
    person: PoseObservation | None = None
    reason = ""
    try:
        while not approach.finished:
            if ports.held():
                approach.stop()
                break
            fresh, seen = eyes.next()
            if fresh:
                person = seen
            cmd = approach.update(person, ports.reading(), ports.now())
            if cmd.reason != reason:
                reason = cmd.reason
                ports.log(f"fall approach: {reason} (driven {approach.driven_m:.2f}m)")
            if approach.finished:
                break
            if not ports.velocity(cmd.linear_mps, 0.0, cmd.angular_radps):
                approach.stop()
                break
            ports.sleep(CONTROL_PERIOD_S)
    finally:
        ports.halt()
    ports.log(f"fall approach finished: {approach.state.value}")
    return True


def _look(ports: FallPorts, config: FallFlowConfig, seconds: float, label: str) -> Look:
    """seconds 동안 쓰러짐 판단. 절반이 지나도 사람이 안 보이면 손목을 숙여 바닥 쪽도 본다."""
    eyes = _Eyes(ports)
    judge = FallJudge(config.judge)
    start = ports.now()
    end = start + seconds
    seen = upright = lying = 0
    moving = None
    looked_down = False
    while ports.now() < end:
        now = ports.now()
        if not looked_down and seen == 0 and now >= start + seconds / 2:
            ports.log(f"fall recheck ({label}): nobody → tilt down")
            ports.arm({"cmd": "tilt", "deg": LOOK_DOWN_DEG}, ARM_TIMEOUTS_S["tilt"])
            looked_down = True
            judge = FallJudge(config.judge)
            eyes.forget()
            end = max(end, ports.now() + seconds / 2)
            continue
        fresh, person = eyes.next()
        if not fresh:
            ports.sleep(FRAME_POLL_S)
            continue
        verdict = judge.update(person, ports.now())
        if person is not None:
            seen += 1
            posture = verdict.reading.posture if verdict.reading is not None else None
            upright += posture is Posture.UPRIGHT
            lying += posture is Posture.LYING
        moving = verdict.moving
        if verdict.fallen:
            ports.log(f"fall recheck ({label}): lying {verdict.lying_s:.1f}s → fallen")
            return Look(Seen.CONFIRMED, verdict.moving)
    ports.log(f"fall recheck ({label}): people {seen}, lying {lying}, upright {upright}")
    if seen == 0:
        return Look(Seen.NONE)
    if seen >= 5 and upright > seen / 2:
        return Look(Seen.UPRIGHT)
    return Look(Seen.UNKNOWN, moving)


def _move_for(ports: FallPorts, velocity: tuple[float, float, float], seconds: float) -> bool:
    """정한 속도로 seconds 동안 (보지 않고 가는 짧은 움직임). 멈춤이면 False."""
    end = ports.now() + seconds
    try:
        while ports.now() < end:
            if ports.held() or not ports.velocity(*velocity):
                return False
            ports.sleep(CONTROL_PERIOD_S)
    finally:
        ports.halt()
    return True


def _drive_to(ports: FallPorts, arrive_m: float, max_m: float) -> float | None:
    """앞 arrive_m까지 곧장 (장애물 0.40m에서 멈춤, 최대 max_m). 멈춘 뒤 앞 거리."""
    if ports.held():
        return None
    driven = 0.0
    last = ports.now()
    ahead = None
    no_reading_since: float | None = None
    try:
        while driven < max_m:
            if ports.held():
                return None
            now = ports.now()
            reading = _fresh(ports, now)
            speed = DRIVE_MPS
            if reading is None:
                # 깊이 카메라가 끊겼다: 서서 기다리고, 오래 끊기면 그만 간다
                no_reading_since = now if no_reading_since is None else no_reading_since
                if now - no_reading_since >= NO_READING_GIVE_UP_S:
                    ports.log("fall recheck: no depth → stop driving")
                    break
                speed = 0.0
            else:
                no_reading_since = None
                ahead = reading.center_m
                if ahead is not None and ahead <= max(arrive_m, OBSTACLE_STOP_M):
                    break
            driven += speed * (now - last)
            last = now
            if not ports.velocity(speed, 0.0, 0.0):
                return None
            ports.sleep(CONTROL_PERIOD_S)
    finally:
        ports.halt()
    ports.log(f"fall recheck: drove {driven:.2f}m, ahead {ahead}")
    return ahead


def _fresh(ports: FallPorts, now: float) -> ObstacleReading | None:
    reading = ports.reading()
    if reading is None or reading.age(now) > READING_MAX_AGE_S:
        return None
    return reading


def _room(ports: FallPorts) -> Room | None:
    reading = _fresh(ports, ports.now())
    if reading is None:
        return None
    return Room(reading.center_m, reading.left_m, reading.right_m, reading.unknown_ratio)


def _recheck_ports(ports: FallPorts, config: FallFlowConfig) -> RecheckPorts:
    return RecheckPorts(
        turn=lambda deg: not ports.held() and ports.turn(deg),
        drive_to=lambda arrive, max_m: _drive_to(ports, arrive, max_m),
        look=lambda seconds, label: _look(ports, config, seconds, label),
        room=lambda: _room(ports),
        back=lambda m: _move_for(ports, (-BACK_MPS, 0.0, 0.0), m / BACK_MPS),
        strafe=lambda m: _move_for(
            ports, (0.0, STRAFE_MPS if m > 0 else -STRAFE_MPS, 0.0), abs(m) / STRAFE_MPS
        ),
        cancelled=ports.held,
        log=ports.log,
    )


def run_fall_track(
    ports: FallPorts,
    should_end: Callable[[], bool],
    cfg: TrackConfig | None = None,
) -> None:
    """확정 뒤 팔 든 채 사람을 화면 가운데에 둔다. should_end()가 True일 때까지 (차는 그대로)."""
    cfg = cfg or TrackConfig()
    eyes = _Eyes(ports)
    pan = 0.0
    tilt_offset = 0.0
    ports.log("fall track: start (arm stays up)")
    while not should_end():
        centers: list[tuple[float, float]] = []
        end = ports.now() + cfg.look_s
        while ports.now() < end and not should_end():
            fresh, person = eyes.next()
            if not fresh:
                ports.sleep(FRAME_POLL_S)
                continue
            if person is not None:
                centers.append(person.center)
        if should_end():
            break
        step = track_step(centers, IMAGE_SIZE, pan, tilt_offset, cfg)
        if step is None:
            ports.sleep(cfg.settle_s)
            continue
        moved = False
        if step.pan_deg is not None and ports.arm(
            {"cmd": "pan", "pan_deg": step.pan_deg}, ARM_TIMEOUTS_S["pan"]
        ):
            pan = step.pan_deg
            moved = True
        if step.tilt_delta_deg is not None and ports.arm(
            {"cmd": "tilt", "deg": step.tilt_delta_deg}, ARM_TIMEOUTS_S["tilt"]
        ):
            tilt_offset += step.tilt_delta_deg
            moved = True
        if moved:
            ports.log(
                f"fall track: off {step.left_deg:+.1f}° left {step.up_deg:+.1f}° up "
                f"→ pan {pan:+.1f}° tilt {tilt_offset:+.1f}°"
            )
            eyes.forget()
            ports.sleep(cfg.settle_s)
    ports.log(f"fall track: end (pan {pan:+.1f}°, tilt {tilt_offset:+.1f}°)")
