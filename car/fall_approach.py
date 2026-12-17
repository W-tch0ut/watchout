"""낙상: 팔을 든 채 손목 카메라로 보며 쓰러진 사람에게 다가가기 (#46).

둘러보기(fall_flow)에서 쓰러진 사람을 찾으면, 팔을 접지 않고 high_wide로 든 채 다가간다.
팔을 접으면 차 카메라(렌즈 높이 9cm)로는 소파에 누운 사람이 안 보이기 때문이다
(2026-12-04 사용자 결정).

규칙 (2026-12-04 사용자 결정: 간 거리로 정하지 말고 사람 앞 1m에 선다,
카메라로 보기 좋게 얼굴 쪽으로)
- 받침은 가운데(0°), 손목 숙임은 사람을 찾았던 각도 그대로 (바닥 15°, 소파 정면).
- 천천히(0.15m/s) 곧장 앞으로 간다. 팔이 35cm를 넘는 자세라 이 흐름에서만 허락된 움직임이다.
- 겨냥: 머리(코·눈·귀 관절)가 보이면 머리, 안 보이면 몸 상자 가운데. 그곳이 화면 가운데에서
  벗어나면 차 방향을 고친다 (10°보다 틀어지면 먼저 제자리에서 돈다). 머리를 겨냥하면 1m 앞에서는
  다리 쪽이 화면 밖으로 잘릴 수 있다 (화면 폭 약 1.3m).
- 도착: 차 깊이 카메라로 잰 앞 거리가 1m 안이면 멈춘다. 바닥에 누우면 몸까지, 소파에 누우면
  소파 앞면까지의 거리다. 깊이 카메라는 2m 안만 재므로 그 전에는 거리를 모른 채 간다.
- 그 밖에 멈춤: 위쪽 장애물 0.40m, 보낸 속도 × 시간으로 3m, 사람을 1.5초 놓침, 40초.
- 부드럽게 (2026-12-15 사용자 결정, 이리 와 car/owner_approach.py와 같은 방식): 사람을 0.5초 안으로
  놓친 것은 서지 않고 마지막으로 본 쪽으로 곧장 간다(돌지는 않음). 출발할 때는 속도를 1초에
  0.3m/s씩 올린다(멈출 때는 바로). 손목 사진 몇 장마다 사람을 놓쳐 그때마다 서고 가기를 되풀이하며
  깔짝거렸다.

이 모듈은 모터·카메라에 접근하지 않는다. 사람 상자와 장애물 거리를 받아 속도만 돌려준다.
실행하는 쪽은 팔이 48cm까지 올라가 있으니 장애물 높이를 ARM_UP_MAX_OBSTACLE_HEIGHT_M까지 봐야 한다.

좌표: 회전 +는 왼쪽(반시계). 화면은 손목 카메라 가로 화면(640×480, 좌우 약 66°).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from car.fall_judge import PoseObservation
from car.obstacle_sensor import ObstacleReading

DEFAULT_IMAGE_WIDTH_PX = 640
DEFAULT_HFOV_DEG = 66.0
# 앞 거리(차 깊이 카메라)가 이만큼 안이면 사람 앞에 도착한 것으로 본다.
DEFAULT_ARRIVE_DISTANCE_M = 1.0
# 머리로 보는 관절: COCO 0 코, 1·2 눈, 3·4 귀. 이 확신도 이상인 것만 쓴다 (FallJudge와 같은 0.5).
HEAD_KEYPOINTS = (0, 1, 2, 3, 4)
DEFAULT_MIN_HEAD_KEYPOINT = 0.5
# 팔을 높이 든 채라 넘어지지 않게 천천히 간다. 0.05는 바퀴가 거의 안 돌았다
# (2026-12-04 실물: 30초 동안 1m 보냈는데 거의 안 감, 사람 다가가기 최소 속도는 0.09).
# 0.10도 느리다는 사용자 의견으로 0.15 (물건 앞에 가기 #117과 같음). 팔을 든 채 흔들리면
# 이 흐름 대신 팔을 접고 다가가는 쪽으로 바꾼다 (사용자 결정).
DEFAULT_DRIVE_MPS = 0.15
MAX_DRIVE_MPS = 0.20
# 거리를 모른 채 가는 동안의 안전 상한 (보낸 속도 × 시간). 한 공간 안이라 넉넉히.
DEFAULT_MAX_DISTANCE_M = 3.0
DEFAULT_MAX_ANGULAR_RADPS = 0.3
DEFAULT_TURN_GAIN = 1.0
# 이보다 틀어지면 앞으로 가지 않고 제자리에서 돈다.
DEFAULT_TURN_IN_PLACE_DEG = 10.0
# 이보다 작으면 돌지 않는다 (좌우로 흔들리지 않게).
DEFAULT_ALIGNED_DEG = 3.0
# 사람 상자가 이보다 오래되면 "안 보인다"로 보고 서서 기다린다.
DEFAULT_SIGHTING_MAX_AGE_S = 0.5
DEFAULT_LOST_TIMEOUT_S = 1.5
# 이만큼 안으로 놓친 것은 서지 않고 마지막으로 본 사람 쪽으로 곧장 간다 (이리 와와 같음)
DEFAULT_MISS_GRACE_S = 0.5
# 출발할 때 속도를 올리는 빠르기 (m/s²): 0.15m/s까지 약 0.5초. 멈출 때는 바로 선다
DEFAULT_ACCEL_MPS2 = 0.3
DEFAULT_OBSTACLE_MAX_AGE_S = 0.5
DEFAULT_OBSTACLE_STOP_M = 0.40  # #80 멈춤 거리와 같음
DEFAULT_MAX_RUN_S = 40.0
# 팔(high_wide) 꼭대기가 바닥에서 약 48cm라, 평소 40cm(팔 35cm + 여유)보다 높게 본다.
ARM_UP_MAX_OBSTACLE_HEIGHT_M = 0.55


class FallApproachState(Enum):
    IDLE = "idle"
    DRIVING = "driving"
    ARRIVED = "arrived"
    """앞 1m 안 (목표)."""
    BLOCKED = "blocked"
    DISTANCE_LIMIT = "distance_limit"
    LOST = "lost"
    TIME_LIMIT = "time_limit"
    STOPPED = "stopped"


_FINISHED = frozenset(
    {
        FallApproachState.ARRIVED,
        FallApproachState.BLOCKED,
        FallApproachState.DISTANCE_LIMIT,
        FallApproachState.LOST,
        FallApproachState.TIME_LIMIT,
        FallApproachState.STOPPED,
    }
)


@dataclass(frozen=True)
class FallApproachConfig:
    image_width_px: int = DEFAULT_IMAGE_WIDTH_PX
    hfov_deg: float = DEFAULT_HFOV_DEG
    arrive_distance_m: float = DEFAULT_ARRIVE_DISTANCE_M
    min_head_keypoint: float = DEFAULT_MIN_HEAD_KEYPOINT
    drive_mps: float = DEFAULT_DRIVE_MPS
    max_distance_m: float = DEFAULT_MAX_DISTANCE_M
    max_angular_radps: float = DEFAULT_MAX_ANGULAR_RADPS
    turn_gain: float = DEFAULT_TURN_GAIN
    turn_in_place_deg: float = DEFAULT_TURN_IN_PLACE_DEG
    aligned_deg: float = DEFAULT_ALIGNED_DEG
    sighting_max_age_s: float = DEFAULT_SIGHTING_MAX_AGE_S
    lost_timeout_s: float = DEFAULT_LOST_TIMEOUT_S
    miss_grace_s: float = DEFAULT_MISS_GRACE_S
    accel_mps2: float = DEFAULT_ACCEL_MPS2
    obstacle_max_age_s: float = DEFAULT_OBSTACLE_MAX_AGE_S
    obstacle_stop_m: float = DEFAULT_OBSTACLE_STOP_M
    max_run_s: float = DEFAULT_MAX_RUN_S

    def __post_init__(self) -> None:
        if self.image_width_px <= 0 or self.hfov_deg <= 0:
            raise ValueError("image width and field of view must be positive")
        if self.arrive_distance_m <= self.obstacle_stop_m:
            raise ValueError("arrive_distance_m must be farther than obstacle_stop_m")
        if not 0 <= self.min_head_keypoint <= 1:
            raise ValueError("min_head_keypoint must be in [0, 1]")
        if not 0 < self.drive_mps <= MAX_DRIVE_MPS:
            raise ValueError(f"drive_mps must be in (0, {MAX_DRIVE_MPS}] (arm is raised)")
        if not 0 <= self.aligned_deg < self.turn_in_place_deg:
            raise ValueError("need 0 <= aligned_deg < turn_in_place_deg")
        if not 0 <= self.miss_grace_s < self.lost_timeout_s:
            raise ValueError("need 0 <= miss_grace_s < lost_timeout_s")
        positives = (
            self.max_distance_m,
            self.max_angular_radps,
            self.turn_gain,
            self.sighting_max_age_s,
            self.lost_timeout_s,
            self.obstacle_max_age_s,
            self.obstacle_stop_m,
            self.max_run_s,
            self.accel_mps2,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("limits and times must be positive")


@dataclass(frozen=True)
class FallApproachCommand:
    linear_mps: float
    angular_radps: float
    reason: str

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.angular_radps == 0.0


def _stop(reason: str) -> FallApproachCommand:
    return FallApproachCommand(0.0, 0.0, reason)


class FallApproach:
    """스레드 안전하지 않다. 실행하는 쪽이 lock으로 감싸서 쓴다."""

    def __init__(self, config: FallApproachConfig | None = None) -> None:
        self._cfg = config or FallApproachConfig()
        self._state = FallApproachState.IDLE
        self._started_at = 0.0
        self._last_seen = 0.0
        self._last_update: float | None = None
        self._driven_m = 0.0
        self._last_linear = 0.0
        self._person: PoseObservation | None = None  # 마지막으로 본 사람 (짧게 놓치면 이쪽으로)

    @property
    def state(self) -> FallApproachState:
        return self._state

    @property
    def finished(self) -> bool:
        return self._state in _FINISHED

    @property
    def driven_m(self) -> float:
        """보낸 속도 × 시간으로 어림한 앞으로 간 거리."""
        return self._driven_m

    def start(self, now: float) -> None:
        self._state = FallApproachState.DRIVING
        self._started_at = now
        self._last_seen = now
        self._last_update = None
        self._driven_m = 0.0
        self._last_linear = 0.0
        self._person = None

    def stop(self) -> FallApproachCommand:
        return self._finish(FallApproachState.STOPPED)

    def update(
        self,
        person: PoseObservation | None,
        obstacle: ObstacleReading | None,
        now: float,
    ) -> FallApproachCommand:
        """사진·장애물 한 번마다 부른다. 돌려준 속도를 다음 부를 때까지 보낸다."""
        if self._state is not FallApproachState.DRIVING:
            return _stop(self._state.value)
        cfg = self._cfg
        since = self._started_at if self._last_update is None else self._last_update
        dt = max(0.0, now - since)
        self._driven_m += self._last_linear * dt
        self._last_update = now

        if now - self._started_at >= cfg.max_run_s:
            return self._finish(FallApproachState.TIME_LIMIT)
        coasting = False
        if person is None or now - person.stamp > cfg.sighting_max_age_s:
            if now - self._last_seen >= cfg.lost_timeout_s:
                return self._finish(FallApproachState.LOST)
            if self._person is None or now - self._last_seen > cfg.miss_grace_s:
                return self._hold("wait")  # 오래 놓치면 서서 기다린다
            person, coasting = self._person, True  # 짧게 놓친 것은 마지막 사람 쪽으로 곧장 간다
        else:
            self._person = person
            self._last_seen = now

        bearing = self.bearing_deg(person)
        if abs(bearing) > cfg.turn_in_place_deg:
            if coasting:
                return self._hold("wait")  # 못 보는 채로 돌지는 않는다
            return self._hold("turn", self._turn_speed(bearing))
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return self._hold("no_data")  # 장애물 카메라가 끊겼으면 서서 기다린다
        if obstacle.center_m is not None and obstacle.center_m <= cfg.arrive_distance_m:
            return self._finish(FallApproachState.ARRIVED)
        if self._is_blocked(obstacle):
            return self._finish(FallApproachState.BLOCKED)
        if self._driven_m >= cfg.max_distance_m:
            return self._finish(FallApproachState.DISTANCE_LIMIT)

        aligned = coasting or abs(bearing) <= cfg.aligned_deg
        angular = 0.0 if aligned else self._turn_speed(bearing)
        linear = min(cfg.drive_mps, self._last_linear + cfg.accel_mps2 * dt)
        self._last_linear = linear
        return FallApproachCommand(linear, angular, "coast" if coasting else "approach")

    # ---------- 화면 판단 ----------

    def head_x(self, person: PoseObservation) -> float | None:
        """머리 관절(코·눈·귀) 중 확신도 기준 이상인 것들의 가로 위치 평균. 없으면 None."""
        kp = person.keypoints
        if kp is None:
            return None
        xs = [float(kp[i, 0]) for i in HEAD_KEYPOINTS if kp[i, 2] >= self._cfg.min_head_keypoint]
        return sum(xs) / len(xs) if xs else None

    def aim_x(self, person: PoseObservation) -> float:
        """겨냥할 가로 위치: 머리가 보이면 머리, 아니면 몸 상자 가운데."""
        head = self.head_x(person)
        return person.center[0] if head is None else head

    def bearing_deg(self, person: PoseObservation) -> float:
        """화면 가운데에서 겨냥할 곳까지의 각도 (왼쪽 +). 받침이 가운데라 차 기준과 같다."""
        cfg = self._cfg
        return (cfg.image_width_px / 2 - self.aim_x(person)) * cfg.hfov_deg / cfg.image_width_px

    # ---------- 안쪽 ----------

    def _is_blocked(self, obstacle: ObstacleReading) -> bool:
        stop = self._cfg.obstacle_stop_m
        if obstacle.center_m is not None and obstacle.center_m <= stop:
            return True
        overhead = obstacle.overhead
        return overhead is not None and overhead.distance_m <= stop

    def _turn_speed(self, bearing_deg: float) -> float:
        limit = self._cfg.max_angular_radps
        return max(-limit, min(limit, self._cfg.turn_gain * math.radians(bearing_deg)))

    def _hold(self, reason: str, angular: float = 0.0) -> FallApproachCommand:
        self._last_linear = 0.0
        return FallApproachCommand(0.0, angular, reason)

    def _finish(self, state: FallApproachState) -> FallApproachCommand:
        self._state = state
        self._last_linear = 0.0
        return _stop(state.value)
