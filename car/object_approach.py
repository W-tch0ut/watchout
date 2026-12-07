"""바닥 물건 앞에 가서 팔이 잡을 수 있는 자리에 서는 주행 판단 (#117).

가져오기 단계 중 2단계 "물건 앞에 가기"다 (1 찾기 · 2 다가가기 · 4 주인한테 가기는 차 쪽,
3 잡기 · 5 건네기는 팔 쪽). 모터·카메라에 접근하지 않는다. 물건 위치(ObjectSighting)와
장애물 거리(ObstacleReading)를 받아 "앞 속도, 옆 속도, 회전 속도, 이유"만 돌려준다.

서는 자리: 물건이 팔 받침 앞 27cm, 좌우 가운데 (성완님이 정한 닿는 칸 15~33cm 안).
깊이 카메라는 15~20cm 안을 못 재므로 끝까지 보면서 갈 수 없다. 그래서
1. 물건 쪽으로 돌고 (align)
2. 남은 거리가 measure_remaining_m이 될 때까지 다가간 뒤 멈추고 (drive)
3. 잠깐 서서 위치를 다시 재고 (settle)
4. 옆걸음으로 좌우를 맞춘 다음, 남은 거리를 아주 천천히 "시간 × 속도"로 간다 (final)
마지막 몇 cm는 팔 손목 카메라가 맞춘다.

도착하면 3단계(잡기)로 넘긴다. 3단계 동안 위치를 고치는 일은 3단계(성완님)가 맡는다.

좌표: 차 중심 기준, x 앞 +, y 왼쪽 + (ROS 규칙과 같음). 회전 +는 왼쪽(반시계).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from car.obstacle_sensor import ObstacleReading

# 성완님(팔) 값, 2026-12-02: 팔이 바닥에서 닿는 칸은 받침 앞 15~33cm, 좌우 ±10cm.
# 처음 목표는 그 가운데(24cm)였는데 인형 가운데가 렌즈 앞 15~16cm에 와서 너무 가까웠다 → 27cm
# (2026-12-07 사용자 결정). 위치는 상자 아래쪽 가운데(바닥에 닿는 앞쪽 끝)로 재서, 물건 가운데는
# 그보다 몇 cm 더 멀다: 앞쪽 끝이 렌즈 앞 15cm면 인형 가운데는 약 18~19cm(받침에서 약 31cm).
DEFAULT_TARGET_FROM_BASE_M = 0.27
REACH_MIN_FROM_BASE_M = 0.15
REACH_MAX_FROM_BASE_M = 0.33
REACH_HALF_WIDTH_M = 0.10
# 이만큼 남았을 때 멈추고 다시 잰다. 그때 물건은 렌즈에서 대략 40~50cm라 깊이로 잘 잰다.
DEFAULT_MEASURE_REMAINING_M = 0.25
# 깊이 카메라는 15~20cm 안을 못 잰다 (#80). 다시 재는 자리는 이보다 충분히 멀어야 한다.
MIN_MEASURE_FROM_LENS_M = 0.30
# 다가가기 속도. 물건 바로 앞에서 서야 해서 사람 다가가기(0.30)보다 느리다.
DEFAULT_DRIVE_MPS = 0.15
MAX_DRIVE_MPS = 0.20
# 마지막 구간(보지 않고 가는 구간) 속도. 느릴수록 "시간 × 속도" 어림이 정확하다.
DEFAULT_FINAL_MPS = 0.05
MAX_FINAL_MPS = 0.10
DEFAULT_MAX_ANGULAR_RADPS = 0.4
# 제자리에서 돌 때 이보다 느리면 바퀴가 거의 안 돈다 (2026-12-04 실물: 0.22rad/s로 40초 동안 약 1°).
# 집 찾기 회전(0.4rad/s)은 잘 돈다.
DEFAULT_MIN_TURN_RADPS = 0.4
DEFAULT_TURN_GAIN = 1.5
# 방향이 이보다 틀어지면 앞으로 가지 않고 제자리에서 돈다.
DEFAULT_TURN_IN_PLACE_RAD = math.radians(10)
# 이보다 작으면 돌지 않는다 (좌우로 흔들리지 않게). 남는 좌우 차이는 마지막에 옆걸음으로 맞춘다.
DEFAULT_ALIGNED_RAD = math.radians(3)
# 좌우가 이보다 어긋나면 마지막에 옆걸음으로 맞춘다 (팔 칸은 ±10cm).
DEFAULT_LATERAL_TOLERANCE_M = 0.02
# 앞뒤가 이보다 작게 남으면 더 가지 않는다.
DEFAULT_FORWARD_TOLERANCE_M = 0.01
# 멈춘 뒤 흔들림이 가라앉을 때까지 기다렸다가 다시 잰다.
DEFAULT_SETTLE_S = 0.5
# 보지 않고 가는 거리 상한. 카메라가 못 보는 구간이라 짧게 둔다.
DEFAULT_MAX_FINAL_FORWARD_M = 0.35
# 뒤와 옆은 카메라가 없어서 더 짧게 둔다.
DEFAULT_MAX_FINAL_BACKWARD_M = 0.10
DEFAULT_MAX_FINAL_SIDE_M = 0.15
# 물건 위치가 이보다 오래되면 "안 보인다"로 본다.
DEFAULT_SIGHTING_MAX_AGE_S = 0.5
# 이만큼 계속 안 보이면 놓친 것으로 보고 멈춘다.
DEFAULT_LOST_TIMEOUT_S = 1.5
DEFAULT_OBSTACLE_MAX_AGE_S = 0.5
# 길 위 장애물이 물건보다 이만큼 이상 가까우면 "물건이 아닌 다른 장애물"로 보고 멈춘다.
DEFAULT_OBSTACLE_MARGIN_M = 0.10
# 길 위 장애물이 이보다 가까우면 부딪히지 않게 멈춘다 (#80 멈춤 거리와 같음).
DEFAULT_OBSTACLE_STOP_M = 0.40
DEFAULT_MAX_RUN_S = 40.0


@dataclass(frozen=True)
class ObjectSighting:
    """잡을 물건의 위치. 차 중심 기준, x 앞 +, y 왼쪽 + (미터)."""

    x_m: float
    y_m: float
    stamp: float

    @property
    def bearing_rad(self) -> float:
        """차 정면에서 물건까지 방향. 왼쪽 +."""
        return math.atan2(self.y_m, self.x_m)


@dataclass(frozen=True)
class ObjectApproachConfig:
    """lens_x_m · arm_base_x_m은 차마다 재서 넣는다 (기본값 없음)."""

    lens_x_m: float
    """차 중심에서 깊이 카메라 렌즈까지 앞쪽 거리."""
    arm_base_x_m: float
    """차 중심에서 팔 받침 축까지 앞쪽 거리. 받침이 중심보다 뒤면 음수 (실제 차 -0.03, #136)."""
    target_from_base_m: float = DEFAULT_TARGET_FROM_BASE_M
    measure_remaining_m: float = DEFAULT_MEASURE_REMAINING_M
    drive_mps: float = DEFAULT_DRIVE_MPS
    final_mps: float = DEFAULT_FINAL_MPS
    max_angular_radps: float = DEFAULT_MAX_ANGULAR_RADPS
    min_turn_radps: float = DEFAULT_MIN_TURN_RADPS
    turn_gain: float = DEFAULT_TURN_GAIN
    turn_in_place_rad: float = DEFAULT_TURN_IN_PLACE_RAD
    aligned_rad: float = DEFAULT_ALIGNED_RAD
    lateral_tolerance_m: float = DEFAULT_LATERAL_TOLERANCE_M
    forward_tolerance_m: float = DEFAULT_FORWARD_TOLERANCE_M
    settle_s: float = DEFAULT_SETTLE_S
    max_final_forward_m: float = DEFAULT_MAX_FINAL_FORWARD_M
    max_final_backward_m: float = DEFAULT_MAX_FINAL_BACKWARD_M
    max_final_side_m: float = DEFAULT_MAX_FINAL_SIDE_M
    sighting_max_age_s: float = DEFAULT_SIGHTING_MAX_AGE_S
    lost_timeout_s: float = DEFAULT_LOST_TIMEOUT_S
    obstacle_max_age_s: float = DEFAULT_OBSTACLE_MAX_AGE_S
    obstacle_margin_m: float = DEFAULT_OBSTACLE_MARGIN_M
    obstacle_stop_m: float = DEFAULT_OBSTACLE_STOP_M
    max_run_s: float = DEFAULT_MAX_RUN_S

    def __post_init__(self) -> None:
        if self.lens_x_m < 0:
            raise ValueError("lens_x_m must not be negative")
        if self.stop_x_m <= self.lens_x_m:
            raise ValueError("the object must stay in front of the lens when the car stops")
        if not REACH_MIN_FROM_BASE_M <= self.target_from_base_m <= REACH_MAX_FROM_BASE_M:
            raise ValueError("target_from_base_m must be inside the arm reach")
        if not 0 < self.measure_remaining_m <= self.max_final_forward_m:
            raise ValueError("need 0 < measure_remaining_m <= max_final_forward_m")
        if self.measure_from_lens_m < MIN_MEASURE_FROM_LENS_M:
            raise ValueError(
                f"object must be at least {MIN_MEASURE_FROM_LENS_M} m from the lens when measuring"
            )
        if not 0 < self.drive_mps <= MAX_DRIVE_MPS:
            raise ValueError(f"drive_mps must be in (0, {MAX_DRIVE_MPS}]")
        if not 0 < self.final_mps <= MAX_FINAL_MPS:
            raise ValueError(f"final_mps must be in (0, {MAX_FINAL_MPS}]")
        if not 0 < self.min_turn_radps <= self.max_angular_radps:
            raise ValueError("need 0 < min_turn_radps <= max_angular_radps")
        if not 0 <= self.aligned_rad < self.turn_in_place_rad:
            raise ValueError("need 0 <= aligned_rad < turn_in_place_rad")
        positives = (
            self.max_angular_radps,
            self.turn_gain,
            self.lateral_tolerance_m,
            self.forward_tolerance_m,
            self.settle_s,
            self.max_final_backward_m,
            self.max_final_side_m,
            self.sighting_max_age_s,
            self.lost_timeout_s,
            self.obstacle_max_age_s,
            self.obstacle_margin_m,
            self.obstacle_stop_m,
            self.max_run_s,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("speeds, tolerances, distances and times must be positive")

    @property
    def stop_x_m(self) -> float:
        """서 있을 때 물건이 있어야 할 앞쪽 위치 (차 중심 기준)."""
        return self.arm_base_x_m + self.target_from_base_m

    @property
    def measure_from_lens_m(self) -> float:
        """다시 잴 때 물건이 렌즈에서 떨어진 거리."""
        return self.stop_x_m + self.measure_remaining_m - self.lens_x_m


class ObjectApproachState(Enum):
    IDLE = "idle"
    ALIGN = "align"
    DRIVE = "drive"
    SETTLE = "settle"
    FINAL = "final"
    ARRIVED = "arrived"
    LOST = "lost"
    BLOCKED = "blocked"
    TIME_LIMIT = "time_limit"


# 한 번 끝나면 다시 start()할 때까지 멈춰 있는 상태
_FINISHED = (
    ObjectApproachState.IDLE,
    ObjectApproachState.ARRIVED,
    ObjectApproachState.LOST,
    ObjectApproachState.BLOCKED,
    ObjectApproachState.TIME_LIMIT,
)


@dataclass(frozen=True)
class ObjectCommand:
    """ROS Twist와 같은 뜻: linear_mps 앞 +, side_mps 왼쪽 +, angular_radps 왼쪽 +."""

    linear_mps: float
    side_mps: float
    angular_radps: float
    reason: str

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.side_mps == 0.0 and self.angular_radps == 0.0


def _stop(reason: str) -> ObjectCommand:
    return ObjectCommand(0.0, 0.0, 0.0, reason)


@dataclass(frozen=True)
class _Segment:
    """보지 않고 가는 한 구간 (옆걸음 또는 앞뒤)."""

    linear_mps: float
    side_mps: float
    duration_s: float
    reason: str


class ObjectApproach:
    """물건 하나에 다가가 서는 판단. update()를 0.1초마다 부른다. 스레드 안전하지 않다."""

    def __init__(self, config: ObjectApproachConfig) -> None:
        self._cfg = config
        self._state = ObjectApproachState.IDLE
        self._started_at = 0.0
        self._last_seen_at = 0.0
        self._settle_from = 0.0
        self._segments: tuple[_Segment, ...] = ()
        self._final_from = 0.0
        self._finish_reason = "idle"

    @property
    def state(self) -> ObjectApproachState:
        return self._state

    @property
    def active(self) -> bool:
        """다가가는 중이면 True (start() 뒤, 끝나거나 멈추기 전)."""
        return self._state not in _FINISHED

    @property
    def finish_reason(self) -> str:
        """끝난 이유 (arrived, lost, obstacle, too_close, too_far, time_limit, stopped 등)."""
        return self._finish_reason

    def start(self, now: float) -> None:
        self._state = ObjectApproachState.ALIGN
        self._started_at = now
        self._last_seen_at = now
        self._segments = ()
        self._finish_reason = ""

    def stop(self) -> None:
        """멈춤 명령. 다음 update()부터 바로 0을 낸다."""
        self._finish(ObjectApproachState.IDLE, "stopped")

    def update(
        self, sighting: ObjectSighting | None, obstacle: ObstacleReading | None, now: float
    ) -> ObjectCommand:
        if self._state in _FINISHED:
            return _stop(self._state.value)
        if now - self._started_at >= self._cfg.max_run_s:
            return self._finish(ObjectApproachState.TIME_LIMIT, "time_limit")
        if self._state is ObjectApproachState.FINAL:
            return self._final_step(now)

        fresh = sighting if self._is_fresh(sighting, now) else None
        if fresh is None:
            if now - self._last_seen_at >= self._cfg.lost_timeout_s:
                return self._finish(ObjectApproachState.LOST, "lost")
            return _stop("wait")  # 한두 장 놓친 것은 서서 기다린다
        self._last_seen_at = now

        if self._state is ObjectApproachState.SETTLE:
            return self._settle_step(fresh, now)
        return self._drive_step(fresh, obstacle, now)

    # ---------- 단계별 ----------

    def _drive_step(
        self, sighting: ObjectSighting, obstacle: ObstacleReading | None, now: float
    ) -> ObjectCommand:
        cfg = self._cfg
        bearing = sighting.bearing_rad
        remaining = sighting.x_m - cfg.stop_x_m
        if remaining <= cfg.measure_remaining_m:
            self._state = ObjectApproachState.SETTLE
            self._settle_from = now
            return _stop("settle")
        if abs(bearing) > cfg.turn_in_place_rad:
            self._state = ObjectApproachState.ALIGN
            return ObjectCommand(0.0, 0.0, self._turn_in_place_speed(bearing), "turn")
        if self._state is ObjectApproachState.ALIGN and abs(bearing) > cfg.aligned_rad:
            return ObjectCommand(0.0, 0.0, self._turn_in_place_speed(bearing), "turn")
        self._state = ObjectApproachState.DRIVE

        blocked = self._blocking_obstacle(sighting, obstacle, now)
        if blocked is not None:
            return blocked
        angular = 0.0 if abs(bearing) <= cfg.aligned_rad else self._turn_speed(bearing)
        return ObjectCommand(cfg.drive_mps, 0.0, angular, "approach")

    def _settle_step(self, sighting: ObjectSighting, now: float) -> ObjectCommand:
        # 멈춘 뒤 settle_s가 지나고 나서 잰 위치만 믿는다 (멈추는 동안 흔들린 값은 버린다)
        cfg = self._cfg
        if sighting.stamp < self._settle_from + cfg.settle_s:
            return _stop("settle")
        segments = self._plan(sighting.x_m - cfg.stop_x_m, sighting.y_m)
        if segments is None:
            return self._finish(ObjectApproachState.BLOCKED, "out_of_range")
        self._begin_final(segments, now)
        return self._final_step(now)

    def _final_step(self, now: float) -> ObjectCommand:
        elapsed = now - self._final_from
        for segment in self._segments:
            if elapsed < segment.duration_s:
                return ObjectCommand(segment.linear_mps, segment.side_mps, 0.0, segment.reason)
            elapsed -= segment.duration_s
        return self._finish(ObjectApproachState.ARRIVED, "arrived")

    # ---------- 도움 함수 ----------

    def _plan(self, forward_m: float, side_m: float) -> tuple[_Segment, ...] | None:
        """옆걸음 → 앞뒤 순서의 구간들. 상한을 넘으면 None."""
        cfg = self._cfg
        if (
            forward_m > cfg.max_final_forward_m
            or -forward_m > cfg.max_final_backward_m
            or abs(side_m) > cfg.max_final_side_m
        ):
            return None
        segments = []
        if abs(side_m) > cfg.lateral_tolerance_m:
            speed = math.copysign(cfg.final_mps, side_m)
            segments.append(_Segment(0.0, speed, abs(side_m) / cfg.final_mps, "final_side"))
        if abs(forward_m) > cfg.forward_tolerance_m:
            speed = math.copysign(cfg.final_mps, forward_m)
            segments.append(_Segment(speed, 0.0, abs(forward_m) / cfg.final_mps, "final_forward"))
        return tuple(segments)

    def _begin_final(self, segments: tuple[_Segment, ...], now: float) -> None:
        self._segments = segments
        self._final_from = now
        self._state = ObjectApproachState.FINAL

    def _blocking_obstacle(
        self, sighting: ObjectSighting, obstacle: ObstacleReading | None, now: float
    ) -> ObjectCommand | None:
        """다가가는 길에 물건이 아닌 장애물이 가까이 있으면 멈춤 명령. 없으면 None."""
        cfg = self._cfg
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return _stop("no_data")  # 카메라가 끊겼으면 서서 기다린다
        center = obstacle.center_m
        if center is None:
            return None
        object_from_lens = sighting.x_m - cfg.lens_x_m
        is_other = center < object_from_lens - cfg.obstacle_margin_m
        if is_other and center <= cfg.obstacle_stop_m:
            return self._finish(ObjectApproachState.BLOCKED, "obstacle")
        return None

    def _turn_speed(self, bearing_rad: float) -> float:
        limit = self._cfg.max_angular_radps
        return max(-limit, min(limit, self._cfg.turn_gain * bearing_rad))

    def _turn_in_place_speed(self, bearing_rad: float) -> float:
        """제자리 회전: 바퀴가 실제로 돌 만큼은 빠르게 (min_turn_radps 이상)."""
        speed = self._turn_speed(bearing_rad)
        return math.copysign(max(abs(speed), self._cfg.min_turn_radps), bearing_rad)

    def _is_fresh(self, sighting: ObjectSighting | None, now: float) -> bool:
        return sighting is not None and now - sighting.stamp <= self._cfg.sighting_max_age_s

    def _finish(self, state: ObjectApproachState, reason: str) -> ObjectCommand:
        self._state = state
        self._finish_reason = reason
        self._segments = ()
        return _stop(reason)


def is_in_reach(sighting: ObjectSighting, config: ObjectApproachConfig) -> bool:
    """지금 물건이 팔이 닿는 칸 안에 있나 (받침 앞 15~33cm, 좌우 ±10cm)."""
    from_base = sighting.x_m - config.arm_base_x_m
    return (
        REACH_MIN_FROM_BASE_M <= from_base <= REACH_MAX_FROM_BASE_M
        and abs(sighting.y_m) <= REACH_HALF_WIDTH_M
    )


# 끝난 이유 → 폰에 보낼 (state, msg). 차 노드가 쓴다 (#169).
_FINISH_STATUS = {
    "arrived": ("arrived", "물건 앞에 왔어요"),
    "obstacle": ("stopped", "물건 앞에 다른 장애물이 있어 멈췄어요"),
    "out_of_range": ("idle", "물건이 팔이 닿는 자리에서 너무 벗어나 멈췄어요"),
    "lost": ("idle", "물건 위치를 놓쳐 멈췄어요"),
    "time_limit": ("idle", "물건 앞에 가는 시간이 지나 멈췄어요"),
    "stopped": ("idle", "멈췄어요"),
}


def finish_status(reason: str) -> tuple[str, str]:
    """끝난 이유에 맞는 status의 state와 msg."""
    return _FINISH_STATUS.get(reason, ("idle", f"물건 앞에 가기를 그만뒀어요 ({reason})"))
