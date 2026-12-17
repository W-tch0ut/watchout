"""이리 와: 팔을 든 채 손목 카메라로 빛을 확인한 사람만 보며 다가가기 (#208).

빛 찾기(OwnerFind)가 빛을 가진 사람 쪽으로 차를 돌려 확인한 뒤에 쓴다.
예전에는 여기서 팔을 접고 차 카메라(렌즈 높이 9cm)로 정면 근처의 아무 사람에게 갔다.
2026-12-10 실물: 앞의 물건 너머 다른 사람에게 갔고, 가까이 가서는 다리만 보여 사람을 자꾸 놓쳤다.
그래서 팔(high_wide, 손목 카메라 약 48cm)을 든 채, 처음 고른 그 사람만 따라간다
(2026-12-10 사용자 결정, 낙상 다가가기 FallApproach와 같은 방식).

규칙
- 처음 고르기: 차가 빛 쪽으로 돌아 섰으니, 화면 가운데에서 lock_max_deg 안의 사람 중 가운데에
  가장 가까운 사람이 주인이다. 그런 사람이 없으면 기다리다가 lost_timeout_s 뒤 lost.
- 따라가기: 앞 사진의 주인 상자와 가장 많이 겹치는 사람, 겹치는 사람이 없으면 가운데가
  max_jump_px 안인 가장 가까운 사람 (fall_flow.pick_person과 같은 방식). 다른 사람이 화면에
  들어와도 그쪽으로 가지 않는다.
- 천천히(0.15m/s) 간다. 팔이 35cm를 넘는 자세라 낙상 흐름과 이리 와에서만 허락된 움직임이다.
  주인 상자 가운데가 25°보다 틀어지면 제자리에서 돌고, 그 안은 가면서 맞추고, 3° 안이면 곧장 간다.
- 도착: 차 깊이 카메라로 잰 앞 거리가 arrive_distance_m 안이고, 주인 상자가 화면 높이의
  close_box_ratio 이상(가까이 있음)이고, 앞을 막은 것이 사람으로 보일 때(앞을 막은 것의 꼭대기가
  min_person_top_m 이상, 최근 0.5초 최고값)만 arrived. 2026-12-10 실물: 다른 물건 바로 뒤에
  앉은 주인이 물건 앞 0.5m에서 화면 78%로 크게 보여 물건을 주인으로 착각했다.
  물건 앞 정지는 안 된다(사용자 결정).
- 앞이 막혔는데 사람이 아니면(또는 주인이 작으면) 옆걸음으로 비켜 간다 (car.sidestep, 팔을 든 채
  0.10m/s로 더 천천히, 한 번에 최대 0.50m, 최대 max_sidesteps번). 비키는 동안에도 손목 카메라로 같은
  주인을 계속 본다. 앞이 뚫리면 다시 주인 쪽으로 돌아 다가간다. 비킬 곳이 없거나 다 비켜도 막혀
  있으면 "도착"이라 하지 않고 blocked로 멈춘다 (폰에 "앞이 막혀 주인한테 못 갔어요").
- 주인을 lost_timeout_s 넘게 놓쳤을 때, 마지막으로 본 주인이 크고 앞 거리가 close_arrive_m 안이며
  앞을 막은 것이 사람으로 보이면 arrived (너무 가까워 화면 밖으로 잘림), 아니면 lost.
- 그 밖에 멈춤: 위쪽 장애물 0.40m, 보낸 속도 × 시간으로 max_distance_m, max_run_s.

이 모듈은 모터·카메라에 접근하지 않는다. 사람 상자와 장애물 거리를 받아 속도만 돌려준다.
실행하는 쪽은 팔이 48cm까지 올라가 있으니 장애물 높이를
fall_approach.ARM_UP_MAX_OBSTACLE_HEIGHT_M(55cm)까지 봐야 한다.

좌표: 회전 +는 왼쪽(반시계). 화면은 손목 카메라 가로 화면(640×480, 좌우 약 66°).
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from car.front_solid import FrontSolid
from car.obstacle_sensor import ObstacleReading
from car.sidestep import Side, Sidestep, SidestepConfig

Box = tuple[float, float, float, float]
"""사람 상자 (x0, y0, x1, y1), 손목 사진 픽셀."""

DEFAULT_IMAGE_WIDTH_PX = 640
DEFAULT_IMAGE_HEIGHT_PX = 480
DEFAULT_HFOV_DEG = 66.0
# 사람 다가가기(#84)와 같은 거리에 선다.
DEFAULT_ARRIVE_DISTANCE_M = 0.50
# 이만큼 화면 높이를 차지하면 주인이 가까이 있다. 실물 기록으로 맞출 값 (2026-12-10 처음 정함).
DEFAULT_CLOSE_BOX_RATIO = 0.5
# 놓쳤을 때 도착으로 보는 앞 거리 (사람 다가가기 close_arrive와 같음).
DEFAULT_CLOSE_ARRIVE_M = 0.70
# 처음 고를 때 화면 가운데에서 이 안의 사람만 (빛을 확인한 뒤 5° 안으로 돌아 섰다).
DEFAULT_LOCK_MAX_DEG = 15.0
# 따라갈 때 겹치는 사람이 없으면 가운데가 이 안인 사람 (낙상 흐름 pick_person과 같음).
DEFAULT_MAX_JUMP_PX = 120.0
# 팔을 든 채 실물로 흔들림이 없었던 속도 (낙상 다가가기, 2026-12-04).
DEFAULT_DRIVE_MPS = 0.15
MAX_DRIVE_MPS = 0.20
DEFAULT_MAX_DISTANCE_M = 4.0  # 한 공간(약 4m × 4m) 안
DEFAULT_MAX_ANGULAR_RADPS = 0.3
DEFAULT_TURN_GAIN = 1.0
# 이보다 틀어져야 서서 돈다. 그 안은 가면서 방향을 맞춘다. 10°는 주인이 조금만 움직여도 서고
# 돌고 다시 출발해 멈췄다 갔다 했다 (2026-12-16 사용자 결정, 사람 다가가기 #84는 20°)
DEFAULT_TURN_IN_PLACE_DEG = 25.0
DEFAULT_ALIGNED_DEG = 3.0
DEFAULT_SIGHTING_MAX_AGE_S = 0.5
DEFAULT_LOST_TIMEOUT_S = 1.5
# 주인을 이만큼 짧게 놓친 것은 서지 않고 마지막으로 본 쪽으로 곧장 간다. 2026-12-11 실물: 손목
# 사진 두 장 중 한 장꼴로 사람을 놓쳐, 그때마다 서고 가기를 되풀이해 팔이 휘청거렸다.
# 2026-12-16 가까이서 더 오래 놓쳐 서기에 0.5초 → 1초 (사용자 결정, lost_timeout_s보다 짧아야 함)
DEFAULT_MISS_GRACE_S = 1.0
# 앞으로 가는 속도를 1초에 이만큼씩만 올린다 (0 → 0.15m/s 약 0.5초). 멈출 때는 바로 0
DEFAULT_ACCEL_MPS2 = 0.3
DEFAULT_OBSTACLE_MAX_AGE_S = 0.5
# 차 깊이 카메라 값이 늦게 와도(0.5초 넘게) 마지막 값이 충분히 멀었으면 이만큼까지는 서지 않고
# 간다. 2026-12-16 실물: 22초 다가가는 동안 깊이 값이 0.7~2초씩 6번 늦어 그때마다 서서 멈칫거림.
# 마지막 앞 거리에서 그동안 간 거리(속도 × 늦은 시간)와 여유를 빼도 0.70m(close_arrive_m)보다
# 멀 때만.
DEFAULT_STALE_DEPTH_MAX_S = 2.0
DEFAULT_STALE_DEPTH_MARGIN_M = 0.15
DEFAULT_OBSTACLE_STOP_M = 0.40  # #80 멈춤 거리와 같음
DEFAULT_MAX_RUN_S = 60.0  # 비켜 가기가 들어가 45초에서 늘림
# 앞을 막은 것의 꼭대기가 이보다 낮으면 사람이 아니다 (바닥의 줄자·신발·책). 차 깊이 카메라는
# 0.5m 앞에서 바닥부터 약 35cm까지 보여 서 있거나 앉은 사람 다리는 넉넉히 넘는다
# (2026-12-11 실물: 주인 2m 앞 바닥의 줄자 앞에서 도착했음)
# 차 깊이 카메라(바닥 9.3cm)는 0.5m 안 사람의 다리 아래쪽만 봐서 꼭대기가 19~26cm로 재진다.
# 20cm에서 한 장(19cm)이 걸려 주인 앞에서 비켜 감 (2026-12-14 실물) → 15cm, 최근 0.5초 최고값
DEFAULT_MIN_PERSON_TOP_M = 0.15
PERSON_TOP_WINDOW_S = 0.5
# 팔을 든 채 옆걸음은 처음이라 사람 다가가기(0.15)보다 천천히 (실물로 흔들림 확인 필요)
ARM_UP_SIDESTEP = SidestepConfig(side_speed_mps=0.10)
DEFAULT_MAX_SIDESTEPS = 2


class OwnerApproachState(Enum):
    IDLE = "idle"
    DRIVING = "driving"
    ARRIVED = "arrived"
    SIDESTEP = "sidestep"
    """주인이 아닌 것에 막혀 옆으로 비켜 가는 중."""
    BLOCKED = "blocked"
    """주인이 아닌 것에 막혔고 비켜 가지도 못함."""
    LOST = "lost"
    DISTANCE_LIMIT = "distance_limit"
    TIME_LIMIT = "time_limit"
    STOPPED = "stopped"


_FINISHED = frozenset(
    set(OwnerApproachState)
    - {OwnerApproachState.IDLE, OwnerApproachState.DRIVING, OwnerApproachState.SIDESTEP}
)

# 끝났을 때 폰에 보낼 (state, msg)
_REPLIES = {
    OwnerApproachState.ARRIVED: ("arrived", "사용자 앞에 왔어요"),
    OwnerApproachState.BLOCKED: ("stopped", "앞이 막혀 주인한테 못 갔어요"),
    OwnerApproachState.LOST: ("idle", "주인을 놓쳐 멈췄어요"),
    OwnerApproachState.DISTANCE_LIMIT: ("idle", "주인한테 가지 못하고 멈췄어요"),
    OwnerApproachState.TIME_LIMIT: ("idle", "주인한테 가지 못하고 멈췄어요"),
    OwnerApproachState.STOPPED: ("idle", "멈췄어요"),
}


def finish_status(state: OwnerApproachState) -> tuple[str, str]:
    """다가가기가 끝난 상태 → 폰에 보낼 (state, msg)."""
    return _REPLIES.get(state, ("idle", "대기 중"))


@dataclass(frozen=True)
class OwnerApproachConfig:
    image_width_px: int = DEFAULT_IMAGE_WIDTH_PX
    image_height_px: int = DEFAULT_IMAGE_HEIGHT_PX
    hfov_deg: float = DEFAULT_HFOV_DEG
    arrive_distance_m: float = DEFAULT_ARRIVE_DISTANCE_M
    close_box_ratio: float = DEFAULT_CLOSE_BOX_RATIO
    close_arrive_m: float = DEFAULT_CLOSE_ARRIVE_M
    lock_max_deg: float = DEFAULT_LOCK_MAX_DEG
    max_jump_px: float = DEFAULT_MAX_JUMP_PX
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
    stale_depth_max_s: float = DEFAULT_STALE_DEPTH_MAX_S
    stale_depth_margin_m: float = DEFAULT_STALE_DEPTH_MARGIN_M
    obstacle_stop_m: float = DEFAULT_OBSTACLE_STOP_M
    max_run_s: float = DEFAULT_MAX_RUN_S
    min_person_top_m: float = DEFAULT_MIN_PERSON_TOP_M
    sidestep: SidestepConfig = ARM_UP_SIDESTEP
    max_sidesteps: int = DEFAULT_MAX_SIDESTEPS

    def __post_init__(self) -> None:
        if self.min_person_top_m < 0:
            raise ValueError("min_person_top_m must be >= 0")
        if self.max_sidesteps < 0:
            raise ValueError("max_sidesteps must be >= 0")
        if self.image_width_px <= 0 or self.image_height_px <= 0 or self.hfov_deg <= 0:
            raise ValueError("image size and field of view must be positive")
        if not 0 < self.close_box_ratio <= 1:
            raise ValueError("close_box_ratio must be in (0, 1]")
        if not self.obstacle_stop_m < self.arrive_distance_m <= self.close_arrive_m:
            raise ValueError("need obstacle_stop_m < arrive_distance_m <= close_arrive_m")
        if not 0 < self.drive_mps <= MAX_DRIVE_MPS:
            raise ValueError(f"drive_mps must be in (0, {MAX_DRIVE_MPS}] (arm is raised)")
        if not 0 <= self.miss_grace_s < self.lost_timeout_s:
            raise ValueError("need 0 <= miss_grace_s < lost_timeout_s")
        if not 0 <= self.aligned_deg < self.turn_in_place_deg:
            raise ValueError("need 0 <= aligned_deg < turn_in_place_deg")
        positives = (
            self.lock_max_deg,
            self.max_jump_px,
            self.max_distance_m,
            self.max_angular_radps,
            self.turn_gain,
            self.sighting_max_age_s,
            self.lost_timeout_s,
            self.accel_mps2,
            self.obstacle_max_age_s,
            self.max_run_s,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("limits and times must be positive")
        if self.stale_depth_max_s < self.obstacle_max_age_s or self.stale_depth_margin_m < 0:
            raise ValueError("need stale_depth_max_s >= obstacle_max_age_s and margin >= 0")


@dataclass(frozen=True)
class Sighting:
    """손목 사진 한 장에서 찾은 사람들."""

    boxes: Sequence[Box]
    stamp: float
    """사진이 온 시각."""


@dataclass(frozen=True)
class OwnerApproachCommand:
    linear_mps: float
    angular_radps: float
    reason: str
    side_mps: float = 0.0
    """옆 속도 (왼쪽 +, 비켜 가는 동안만)."""

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.angular_radps == 0.0 and self.side_mps == 0.0


def _stop(reason: str) -> OwnerApproachCommand:
    return OwnerApproachCommand(0.0, 0.0, reason)


def overlap(a: Box, b: Box) -> float:
    """두 상자가 겹친 넓이 / 합친 넓이 (IoU)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class OwnerApproach:
    """스레드 안전하지 않다. 실행하는 쪽이 한 스레드에서만 부른다."""

    def __init__(self, config: OwnerApproachConfig | None = None) -> None:
        self._cfg = config or OwnerApproachConfig()
        self._state = OwnerApproachState.IDLE
        self._started_at = 0.0
        self._last_seen = 0.0
        self._last_update: float | None = None
        self._driven_m = 0.0
        self._last_linear = 0.0
        self._owner: Box | None = None
        self._sidestep = Sidestep(self._cfg.sidestep)
        self._sidesteps = 0
        self._front: FrontSolid | None = None
        self._tops: deque[tuple[float, float]] = deque()  # (시각, 앞 꼭대기 높이)

    @property
    def state(self) -> OwnerApproachState:
        return self._state

    @property
    def finished(self) -> bool:
        return self._state in _FINISHED

    @property
    def owner_box(self) -> Box | None:
        """마지막으로 본 주인 상자 (아직 못 골랐으면 None)."""
        return self._owner

    @property
    def driven_m(self) -> float:
        """보낸 속도 × 시간으로 어림한 앞으로 간 거리."""
        return self._driven_m

    def start(self, now: float) -> None:
        self._state = OwnerApproachState.DRIVING
        self._started_at = now
        self._last_seen = now
        self._last_update = None
        self._driven_m = 0.0
        self._last_linear = 0.0
        self._owner = None
        self._sidestep.cancel()
        self._sidesteps = 0
        self._front = None
        self._tops.clear()

    def stop(self) -> OwnerApproachCommand:
        return self._finish(OwnerApproachState.STOPPED)

    def update(
        self,
        sighting: Sighting | None,
        obstacle: ObstacleReading | None,
        now: float,
        front: FrontSolid | None = None,
    ) -> OwnerApproachCommand:
        """사진·장애물을 볼 때마다 부른다. 돌려준 속도를 다음 부를 때까지 보낸다.

        front: 앞이 가까울 때 앞을 막은 점들이 앞쪽에 몰렸는지 (front_solid).
        없으면 사람으로 보지 않는다.
        """
        if self._state not in (OwnerApproachState.DRIVING, OwnerApproachState.SIDESTEP):
            return _stop(self._state.value)
        self._front = front
        if front is not None and front.ratio is not None and front.top_m is not None:
            self._tops.append((now, front.top_m))
        while self._tops and now - self._tops[0][0] > PERSON_TOP_WINDOW_S:
            self._tops.popleft()
        cfg = self._cfg
        since = self._started_at if self._last_update is None else self._last_update
        dt = max(0.0, now - since)
        self._driven_m += self._last_linear * dt
        self._last_update = now

        if now - self._started_at >= cfg.max_run_s:
            return self._finish(OwnerApproachState.TIME_LIMIT)
        owner = None
        if sighting is not None and now - sighting.stamp <= cfg.sighting_max_age_s:
            owner = self.pick(sighting.boxes)
        coasting = False
        if owner is None:
            if now - self._last_seen >= cfg.lost_timeout_s:
                return self._lost(obstacle, now)
            missed_s = now - self._last_seen
            if (
                self._state is OwnerApproachState.SIDESTEP
                or self._owner is None
                or missed_s > cfg.miss_grace_s
            ):
                self._sidestep.pause(now)
                return self._hold("wait")  # 오래 놓치면 서서 기다린다
            owner, coasting = self._owner, True  # 짧게 놓친 것은 마지막 주인으로 곧장 간다
        else:
            self._owner = owner
            self._last_seen = now

        if self._state is OwnerApproachState.SIDESTEP:
            stepping = self._step_aside(obstacle, now)
            if stepping is not None:
                return stepping
        bearing = self.bearing_deg(owner)
        if abs(bearing) > cfg.turn_in_place_deg:
            if coasting:
                return self._hold("wait")  # 못 보는 채로 돌지는 않는다
            return self._hold("turn", self._turn_speed(bearing))
        late = obstacle is not None and obstacle.age(now) > cfg.obstacle_max_age_s
        if obstacle is None or (late and not self._late_depth_ok(obstacle, now)):
            return self._hold("no_data")  # 장애물 카메라가 끊겼으면 서서 기다린다
        if obstacle.center_m is not None and obstacle.center_m <= cfg.arrive_distance_m:
            if self.is_close(owner) and self.front_is_person():
                return self._finish(OwnerApproachState.ARRIVED)
            return self._begin_sidestep(obstacle, bearing, now)
        overhead = obstacle.overhead
        if overhead is not None and overhead.distance_m <= cfg.obstacle_stop_m:
            return self._finish(OwnerApproachState.BLOCKED)
        if self._driven_m >= cfg.max_distance_m:
            return self._finish(OwnerApproachState.DISTANCE_LIMIT)

        aligned = coasting or abs(bearing) <= cfg.aligned_deg
        angular = 0.0 if aligned else self._turn_speed(bearing)
        linear = min(cfg.drive_mps, self._last_linear + cfg.accel_mps2 * dt)
        self._last_linear = linear
        reason = "coast" if coasting else "depth_late" if late else "approach"
        return OwnerApproachCommand(linear, angular, reason)

    def _late_depth_ok(self, obstacle: ObstacleReading, now: float) -> bool:
        """늦게 온 깊이 값이라도 그대로 가도 되나: 오래되지 않았고, 그동안 갔을 거리를 빼도 멀다."""
        cfg = self._cfg
        age = obstacle.age(now)
        if age > cfg.stale_depth_max_s:
            return False
        moved = cfg.drive_mps * age + cfg.stale_depth_margin_m
        if obstacle.center_m is not None and obstacle.center_m - moved < cfg.close_arrive_m:
            return False
        overhead = obstacle.overhead
        return overhead is None or overhead.distance_m - moved > cfg.obstacle_stop_m

    # ---------- 화면 판단 ----------

    def pick(self, boxes: Sequence[Box]) -> Box | None:
        """사람 상자들 중 주인. 처음이면 화면 가운데 근처, 그다음은 앞 사진의 주인과 같은 사람."""
        if not boxes:
            return None
        cfg = self._cfg
        if self._owner is None:
            near = [b for b in boxes if abs(self.bearing_deg(b)) <= cfg.lock_max_deg]
            return min(near, key=lambda b: abs(self.bearing_deg(b))) if near else None
        prev = self._owner
        best = max(boxes, key=lambda b: overlap(b, prev))
        if overlap(best, prev) > 0.0:
            return best
        nearest = min(boxes, key=lambda b: math.dist(_center(b), _center(prev)))
        return nearest if math.dist(_center(nearest), _center(prev)) <= cfg.max_jump_px else None

    def bearing_deg(self, box: Box) -> float:
        """화면 가운데에서 상자 가운데까지의 각도 (왼쪽 +). 받침이 가운데라 차 기준과 같다."""
        cfg = self._cfg
        return (cfg.image_width_px / 2 - _center(box)[0]) * cfg.hfov_deg / cfg.image_width_px

    def is_close(self, box: Box) -> bool:
        """주인이 화면에서 크게(가까이) 보이는가."""
        return box[3] - box[1] >= self._cfg.close_box_ratio * self._cfg.image_height_px

    def front_is_person(self) -> bool:
        """앞을 막은 것이 사람(다리)으로 보이는가. 모르면 아니다(물건 앞에서 서지 않게)."""
        # 앞쪽 몰림 비율은 보지 않는다: 서 있는 사람 0.596, 가는 물건 다리 1.00, 소파의 사람
        # 0.15~0.78로 사람과 물건을 못 가른다 (2026-12-11 실물). 시연에 큰 장애물은 안 쓰고 줄자
        # 같은 낮은 것만 쓸 수 있어서 높이만 본다 (2026-12-11 사용자 결정).
        # 한 장이 낮게 재지는 것은 최근 0.5초 최고값으로 넘긴다 (2026-12-14 실물)
        if self._front is None or self._front.ratio is None:
            return False  # 앞을 못 봄
        if self._front.top_m is None:
            return True
        top = max(t for _, t in self._tops) if self._tops else self._front.top_m
        return top >= self._cfg.min_person_top_m

    # ---------- 안쪽 ----------

    def _begin_sidestep(
        self, obstacle: ObstacleReading, bearing_deg: float, now: float
    ) -> OwnerApproachCommand:
        """주인이 아닌 것에 막혔다. 비켜 갈 수 있으면 시작하고, 아니면 blocked."""
        prefer = Side.RIGHT if bearing_deg < 0 else Side.LEFT  # 주인이 조금이라도 치우친 쪽
        if self._sidesteps >= self._cfg.max_sidesteps or not self._sidestep.begin(
            obstacle, prefer, now
        ):
            return self._finish(OwnerApproachState.BLOCKED)
        self._sidesteps += 1
        self._state = OwnerApproachState.SIDESTEP
        return self._side_command(obstacle, now)

    def _step_aside(
        self, obstacle: ObstacleReading | None, now: float
    ) -> OwnerApproachCommand | None:
        """비켜 가는 중. 계속 비키면 그 속도, 다 비켰으면 None(다시 다가가기)."""
        if obstacle is None or obstacle.age(now) > self._cfg.obstacle_max_age_s:
            self._sidestep.pause(now)
            return self._hold("no_data")
        return self._side_command(obstacle, now)

    def _side_command(self, obstacle: ObstacleReading, now: float) -> OwnerApproachCommand | None:
        side = self._sidestep.update(obstacle, now)
        if side is not None:
            self._last_linear = 0.0
            return OwnerApproachCommand(0.0, 0.0, "sidestep", side_mps=side)
        if self._sidestep.blocked:
            return self._finish(OwnerApproachState.BLOCKED)
        self._state = OwnerApproachState.DRIVING  # 앞이 뚫렸다: 주인 쪽으로 돌아 다시 다가간다
        return None

    def _lost(self, obstacle: ObstacleReading | None, now: float) -> OwnerApproachCommand:
        cfg = self._cfg
        near = (
            obstacle is not None
            and obstacle.age(now) <= cfg.obstacle_max_age_s
            and obstacle.center_m is not None
            and obstacle.center_m <= cfg.close_arrive_m
        )
        if (
            near
            and self._owner is not None
            and self.is_close(self._owner)
            and self.front_is_person()
        ):
            return self._finish(OwnerApproachState.ARRIVED)  # 너무 가까워 화면 밖으로 잘림
        return self._finish(OwnerApproachState.LOST)

    def _turn_speed(self, bearing_deg: float) -> float:
        limit = self._cfg.max_angular_radps
        return max(-limit, min(limit, self._cfg.turn_gain * math.radians(bearing_deg)))

    def _hold(self, reason: str, angular: float = 0.0) -> OwnerApproachCommand:
        self._last_linear = 0.0
        return OwnerApproachCommand(0.0, angular, reason)

    def _finish(self, state: OwnerApproachState) -> OwnerApproachCommand:
        self._sidestep.cancel()
        self._state = state
        self._last_linear = 0.0
        return _stop(state.value)
