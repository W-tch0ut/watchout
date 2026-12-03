"""하우스(집)로 돌아가는 주행 판단 (하우스 복귀).

방법 C "기억 + 마커":
1. 기억: 차가 보낸 속도로 움직인 만큼을 더해 "집 기준 지금 위치"를 어림한다 (HomeTracker).
   집 기준 좌표 = 집 안에 서 있을 때의 차 자리가 원점, 집 안쪽(뒷벽) 방향이 +x, 왼쪽 +y.
2. 마커: 집 뒷벽 마커가 보일 때마다 그 값으로 위치를 고친다 (오차가 쌓이지 않게).
3. 주행 (HomeReturn): 집 입구 앞 entry_m 지점까지 가서 집을 바라본다
   → 멈춰서 마커로 위치를 다시 잰다 → 입구 줄에 맞으면 마커를 보면서 천천히 들어간다.
   마커가 안 보이면 제자리에서 돌며 찾는다.

모터·카메라에 접근하지 않는다. 위치(Pose)·마커를 본 시각·장애물 거리를 받아
"앞 속도, 옆 속도, 회전 속도, 이유"만 돌려준다. 그래서 차 없이 테스트한다.
좌표는 ROS 규칙(앞 +x, 왼쪽 +y, 반시계 회전 +)이다.

나갈 때: 집 안에서는 앞이 벽이라 바로 앞으로 가면 안 된다. exit_motions()가
"뒤로 exit_m → 180° 돌기"를 만든다 (뒤로 가기는 car/motion.py 상한 30cm 안).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from car.home_marker import MarkerSighting
from car.motion import MAX_BACKWARD_CM, Motion, MotionKind
from car.obstacle_sensor import ObstacleReading
from car.overhead_memory import Pose

# 집 안에 서 있을 때 마커까지 거리 기본값 (차 중심 → 마커). 켤 때 집 안에서 보이면 그 값을 배운다.
DEFAULT_DOCK_MARKER_X_M = 0.30
# 입구 앞 대기 지점: 집 안 자리에서 이만큼 앞(집 밖).
# 마커가 화면에 잘 보이고, 집 앞면과 안 부딪히는 거리.
DEFAULT_ENTRY_M = 0.70
# 기억으로 가는 속도 (사람 다가가기 0.2보다 느리게).
DEFAULT_DRIVE_MPS = 0.15
# 집에 들어갈 때 속도. 느릴수록 마커 위치를 자주 고친다.
DEFAULT_DOCK_MPS = 0.06
# 들어가면서 좌우를 맞추는 옆걸음 상한 (옆은 카메라가 못 보니 아주 느리게).
DEFAULT_DOCK_SIDE_MPS = 0.03
DEFAULT_MAX_ANGULAR_RADPS = 0.4
DEFAULT_TURN_GAIN = 1.5
DEFAULT_SIDE_GAIN = 1.0
DEFAULT_TURN_IN_PLACE_RAD = math.radians(15)
DEFAULT_ALIGNED_RAD = math.radians(4)
# 입구 지점에 이만큼 가까우면 도착
DEFAULT_POSITION_TOLERANCE_M = 0.05
# 들어가기 전에 입구 줄에서 좌우가 이 안이어야 한다
DEFAULT_LATERAL_TOLERANCE_M = 0.04
# 입구 맞추기를 이만큼 다시 해도 안 맞으면, 이 좌우 차이까지는 들어가면서 옆걸음으로 맞춘다
DEFAULT_MAX_ALIGN_ROUNDS = 3
DEFAULT_MAX_DOCK_LATERAL_M = 0.10
# 남은 거리가 이 안이면 도착
DEFAULT_FORWARD_TOLERANCE_M = 0.01
# 집 안 자리에서 이만큼 남았으면 마커가 안 보여도(너무 가까움) 기억으로 마저 간다
DEFAULT_MAX_BLIND_M = 0.12
DEFAULT_SETTLE_S = 0.5
# 멈춘 뒤 이만큼 기다려도 마커가 안 보이면 돌면서 찾는다
DEFAULT_FIX_WAIT_S = 1.0
DEFAULT_FIX_MAX_AGE_S = 0.5
DEFAULT_LOST_TIMEOUT_S = 1.5
DEFAULT_SEARCH_RADPS = 0.4
DEFAULT_OBSTACLE_MAX_AGE_S = 0.5
DEFAULT_OBSTACLE_STOP_M = 0.40
# 목표 지점 너머 장애물은 무시한다: 도착했을 때 렌즈 앞에 이만큼은 남아야 한다
DEFAULT_MIN_CLEARANCE_M = 0.15
DEFAULT_MAX_RUN_S = 90.0
# 마커로 잰 위치를 이 비율만큼 믿는다 (한 장의 흔들림을 줄인다, 0.1초마다)
DEFAULT_FIX_GAIN = 0.4
# 나갈 때 뒤로 가는 거리 (집 깊이 + 여유). motion.py 뒤 상한 30cm 안.
DEFAULT_EXIT_M = 0.30
EXIT_SPEED_MPS = 0.10
# 켤 때 마커가 이보다 가까우면 "집 안에서 켜졌다"로 본다
DOCKED_MAX_MARKER_X_M = 0.50
LEARN_SAMPLES = 10


def wrap_angle(rad: float) -> float:
    """-π ~ π 로 맞춘다."""
    return math.atan2(math.sin(rad), math.cos(rad))


@dataclass(frozen=True)
class HomeConfig:
    entry_m: float = DEFAULT_ENTRY_M
    drive_mps: float = DEFAULT_DRIVE_MPS
    dock_mps: float = DEFAULT_DOCK_MPS
    dock_side_mps: float = DEFAULT_DOCK_SIDE_MPS
    max_angular_radps: float = DEFAULT_MAX_ANGULAR_RADPS
    turn_gain: float = DEFAULT_TURN_GAIN
    side_gain: float = DEFAULT_SIDE_GAIN
    turn_in_place_rad: float = DEFAULT_TURN_IN_PLACE_RAD
    aligned_rad: float = DEFAULT_ALIGNED_RAD
    position_tolerance_m: float = DEFAULT_POSITION_TOLERANCE_M
    lateral_tolerance_m: float = DEFAULT_LATERAL_TOLERANCE_M
    max_align_rounds: int = DEFAULT_MAX_ALIGN_ROUNDS
    max_dock_lateral_m: float = DEFAULT_MAX_DOCK_LATERAL_M
    forward_tolerance_m: float = DEFAULT_FORWARD_TOLERANCE_M
    max_blind_m: float = DEFAULT_MAX_BLIND_M
    settle_s: float = DEFAULT_SETTLE_S
    fix_wait_s: float = DEFAULT_FIX_WAIT_S
    fix_max_age_s: float = DEFAULT_FIX_MAX_AGE_S
    lost_timeout_s: float = DEFAULT_LOST_TIMEOUT_S
    search_radps: float = DEFAULT_SEARCH_RADPS
    obstacle_max_age_s: float = DEFAULT_OBSTACLE_MAX_AGE_S
    obstacle_stop_m: float = DEFAULT_OBSTACLE_STOP_M
    min_clearance_m: float = DEFAULT_MIN_CLEARANCE_M
    max_run_s: float = DEFAULT_MAX_RUN_S
    exit_m: float = DEFAULT_EXIT_M

    def __post_init__(self) -> None:
        positives = (
            self.entry_m,
            self.drive_mps,
            self.dock_mps,
            self.dock_side_mps,
            self.max_angular_radps,
            self.turn_gain,
            self.side_gain,
            self.position_tolerance_m,
            self.lateral_tolerance_m,
            self.forward_tolerance_m,
            self.settle_s,
            self.fix_wait_s,
            self.fix_max_age_s,
            self.lost_timeout_s,
            self.search_radps,
            self.obstacle_max_age_s,
            self.obstacle_stop_m,
            self.max_run_s,
            self.exit_m,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("speeds, distances, gains and times must be positive")
        if not 0 <= self.aligned_rad < self.turn_in_place_rad:
            raise ValueError("need 0 <= aligned_rad < turn_in_place_rad")
        if self.max_align_rounds < 1:
            raise ValueError("max_align_rounds must be at least 1")
        if self.exit_m * 100 > MAX_BACKWARD_CM:
            raise ValueError(f"exit_m must be at most {MAX_BACKWARD_CM / 100} m (no rear camera)")
        if self.max_blind_m < 0 or self.min_clearance_m < 0:
            raise ValueError("max_blind_m and min_clearance_m must not be negative")


# ---------- 위치 기억 ----------


class HomeTracker:
    """집 기준 차 위치를 기억한다. 스레드 안전하지 않다 (노드에서 lock으로 감싼다).

    - advance(): 0.1초마다 보낸 속도로 위치를 옮긴다 (바퀴 엔코더가 없어 미끄러진 만큼 틀린다).
    - fix(): 마커가 보이면 그 값 쪽으로 위치를 당긴다 (fix_gain 비율).
    - 집 안 마커 위치(dock_marker)는 켤 때 집 안에서 본 값을 배운다. 못 배우면 기본값을 쓴다.
    """

    def __init__(
        self,
        dock_marker_x_m: float = DEFAULT_DOCK_MARKER_X_M,
        fix_gain: float = DEFAULT_FIX_GAIN,
    ) -> None:
        if dock_marker_x_m <= 0:
            raise ValueError("dock_marker_x_m must be positive")
        if not 0 < fix_gain <= 1:
            raise ValueError("fix_gain must be in (0, 1]")
        self._fix_gain = fix_gain
        # 집 안 자리에서 본 마커 (집 기준 좌표의 마커 위치·방향)
        self._dock_marker = Pose(dock_marker_x_m, 0.0, 0.0)
        self._pose = Pose()
        self._pose_known = False
        self._docked = False
        self._moved = False
        self._ever_seen = False
        self._last_fix_at = -math.inf
        self._learn: list[MarkerSighting] = []
        self._learned = False

    @property
    def pose(self) -> Pose:
        return self._pose

    @property
    def pose_known(self) -> bool:
        """마커를 본 적이 있거나 집 안에서 켜졌으면 True. 아니면 위치는 모르는 것이다."""
        return self._pose_known

    @property
    def docked(self) -> bool:
        """집 안에 서 있다 (나갈 때 exit_motions가 필요하다)."""
        return self._docked

    @property
    def ever_seen(self) -> bool:
        """한 번이라도 마커를 봤다 (집이 있는 곳에서만 자동 복귀하려고 쓴다)."""
        return self._ever_seen

    @property
    def learned(self) -> bool:
        return self._learned

    @property
    def last_fix_at(self) -> float:
        return self._last_fix_at

    @property
    def dock_marker(self) -> Pose:
        return self._dock_marker

    @property
    def learning(self) -> bool:
        """켠 뒤 아직 안 움직였고 집 안 마커를 다 배우지 않았다 (이때만 마커를 찾는다)."""
        return not self._moved and not self._learned

    def advance(self, linear_mps: float, side_mps: float, angular_radps: float, dt: float) -> None:
        if dt <= 0:
            return
        if linear_mps or side_mps or angular_radps:
            self._moved = True
            self._docked = False
        mid = self._pose.theta + angular_radps * dt / 2
        c, s = math.cos(mid), math.sin(mid)
        self._pose = Pose(
            x=self._pose.x + (linear_mps * c - side_mps * s) * dt,
            y=self._pose.y + (linear_mps * s + side_mps * c) * dt,
            theta=wrap_angle(self._pose.theta + angular_radps * dt),
        )

    def leave_dock(self) -> None:
        """나가기 시작했다 (이제 집 안이 아니다)."""
        self._docked = False
        self._moved = True

    def set_docked(self) -> None:
        """집에 들어왔다 → 위치를 원점으로 (쌓인 오차를 지운다)."""
        self._pose = Pose()
        self._pose_known = True
        self._docked = True

    def pose_from_marker(self, sighting: MarkerSighting) -> Pose:
        """마커 한 장 → 집 기준 차 위치. 집 기준 마커 자세 ∘ (차 기준 마커 자세)⁻¹."""
        m = self._dock_marker
        theta = wrap_angle(m.theta - sighting.heading_rad)
        c, s = math.cos(theta), math.sin(theta)
        x = m.x - (sighting.x_m * c - sighting.y_m * s)
        y = m.y - (sighting.x_m * s + sighting.y_m * c)
        return Pose(x, y, theta)

    def observe(self, sighting: MarkerSighting) -> None:
        """마커를 봤다. 켤 때 집 안이면 배우고, 아니면 위치를 고친다."""
        self._ever_seen = True
        if self.learning:
            self._learn_step(sighting)
            return
        measured = self.pose_from_marker(sighting)
        if not self._pose_known:
            self._pose = measured  # 처음 본 값은 그대로 믿는다
        else:
            g = self._fix_gain
            p = self._pose
            self._pose = Pose(
                x=p.x + g * (measured.x - p.x),
                y=p.y + g * (measured.y - p.y),
                theta=wrap_angle(p.theta + g * wrap_angle(measured.theta - p.theta)),
            )
        self._pose_known = True
        self._last_fix_at = sighting.stamp

    def _learn_step(self, sighting: MarkerSighting) -> None:
        if sighting.x_m > DOCKED_MAX_MARKER_X_M:
            return  # 멀리 있는 마커 = 집 밖에서 켜졌다. 배우지 않는다.
        self._learn.append(sighting)
        if len(self._learn) < LEARN_SAMPLES:
            return
        n = len(self._learn)
        heading = math.atan2(
            sum(math.sin(s.heading_rad) for s in self._learn) / n,
            sum(math.cos(s.heading_rad) for s in self._learn) / n,
        )
        self._dock_marker = Pose(
            sum(s.x_m for s in self._learn) / n,
            sum(s.y_m for s in self._learn) / n,
            heading,
        )
        self._learn = []
        self._learned = True
        self._last_fix_at = sighting.stamp
        self.set_docked()


# ---------- 돌아가기 판단 ----------


class HomeState(Enum):
    IDLE = "idle"
    TO_ENTRY = "to_entry"
    FACE_HOUSE = "face_house"
    SETTLE = "settle"
    SEARCH = "search"
    DOCK = "dock"
    DOCKED = "docked"
    LOST = "lost"
    BLOCKED = "blocked"
    TIME_LIMIT = "time_limit"


_FINISHED = (
    HomeState.IDLE,
    HomeState.DOCKED,
    HomeState.LOST,
    HomeState.BLOCKED,
    HomeState.TIME_LIMIT,
)


@dataclass(frozen=True)
class HomeCommand:
    """ROS Twist와 같은 뜻: linear_mps 앞 +, side_mps 왼쪽 +, angular_radps 왼쪽 +."""

    linear_mps: float
    side_mps: float
    angular_radps: float
    reason: str

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.side_mps == 0.0 and self.angular_radps == 0.0


def _stop(reason: str) -> HomeCommand:
    return HomeCommand(0.0, 0.0, 0.0, reason)


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


class HomeReturn:
    """집으로 돌아가는 판단. update()를 0.1초마다 부른다. 스레드 안전하지 않다."""

    def __init__(self, config: HomeConfig | None = None) -> None:
        self._cfg = config or HomeConfig()
        self._state = HomeState.IDLE
        self._started_at = 0.0
        self._phase_from = 0.0
        self._rounds = 0
        self._search_sign = 1.0
        self._finish_reason = "idle"

    @property
    def state(self) -> HomeState:
        return self._state

    @property
    def active(self) -> bool:
        return self._state not in _FINISHED

    @property
    def finish_reason(self) -> str:
        """끝난 이유 (docked, not_found, marker_lost, cannot_align, obstacle, no_data,
        time_limit, stopped)."""
        return self._finish_reason

    def start(self, now: float, pose_known: bool) -> None:
        """위치를 알면 입구 앞으로, 모르면 제자리에서 돌며 마커부터 찾는다."""
        self._started_at = now
        self._rounds = 0
        self._finish_reason = ""
        if pose_known:
            self._state = HomeState.TO_ENTRY
        else:
            self._begin_search(now, 1.0)

    def stop(self) -> None:
        """멈춤 명령. 다음 update()부터 바로 0을 낸다."""
        self._finish(HomeState.IDLE, "stopped")

    def update(
        self, pose: Pose, last_fix_at: float, obstacle: ObstacleReading | None, now: float
    ) -> HomeCommand:
        if not self.active:
            return _stop(self._state.value)
        if now - self._started_at >= self._cfg.max_run_s:
            return self._finish(HomeState.TIME_LIMIT, "time_limit")
        if self._state is HomeState.TO_ENTRY:
            return self._to_entry(pose, obstacle, now)
        if self._state is HomeState.FACE_HOUSE:
            return self._face_house(pose, now)
        if self._state is HomeState.SETTLE:
            return self._settle(pose, last_fix_at, now)
        if self._state is HomeState.SEARCH:
            return self._search(pose, last_fix_at, now)
        return self._dock(pose, last_fix_at, now)

    # ---------- 단계별 ----------

    def _to_entry(self, pose: Pose, obstacle: ObstacleReading | None, now: float) -> HomeCommand:
        cfg = self._cfg
        forward, left = pose.to_car(-cfg.entry_m, 0.0)
        distance = math.hypot(forward, left)
        if distance <= cfg.position_tolerance_m:
            self._state = HomeState.FACE_HOUSE
            return self._face_house(pose, now)
        bearing = math.atan2(left, forward)
        if abs(bearing) > cfg.turn_in_place_rad:
            return HomeCommand(0.0, 0.0, self._turn(bearing), "turn_to_entry")
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return _stop("no_data")  # 카메라가 끊겼으면 서서 기다린다
        center = obstacle.center_m
        if (
            center is not None
            and center <= cfg.obstacle_stop_m
            and center - distance < cfg.min_clearance_m
        ):
            return self._finish(HomeState.BLOCKED, "obstacle")
        angular = 0.0 if abs(bearing) <= cfg.aligned_rad else self._turn(bearing)
        speed = min(cfg.drive_mps, max(distance, cfg.dock_mps))  # 다 와 가면 늦춘다
        return HomeCommand(speed, 0.0, angular, "to_entry")

    def _face_house(self, pose: Pose, now: float) -> HomeCommand:
        error = wrap_angle(0.0 - pose.theta)
        if abs(error) <= self._cfg.aligned_rad:
            self._state = HomeState.SETTLE
            self._phase_from = now
            return _stop("settle")
        return HomeCommand(0.0, 0.0, self._turn(error), "face_house")

    def _settle(self, pose: Pose, last_fix_at: float, now: float) -> HomeCommand:
        # 멈추고 settle_s가 지난 뒤에 본 마커만 믿는다 (흔들리는 동안의 값은 버린다)
        cfg = self._cfg
        waited = now - self._phase_from
        if waited < cfg.settle_s:
            return _stop("settle")
        if last_fix_at < self._phase_from + cfg.settle_s:
            if waited >= cfg.settle_s + cfg.fix_wait_s:
                # 집 쪽을 보는데 마커가 안 보인다 → 기억이 틀렸다.
                # 집이 있을 것 같은 쪽부터 돌며 찾는다.
                _, left = pose.to_car(0.0, 0.0)
                self._begin_search(now, 1.0 if left >= 0 else -1.0)
                return _stop("search")
            return _stop("wait_marker")
        lined_up = (
            abs(pose.y) <= cfg.lateral_tolerance_m
            and abs(wrap_angle(pose.theta)) <= cfg.aligned_rad
            and pose.x < 0
        )
        if lined_up:
            self._state = HomeState.DOCK
            return _stop("dock")
        self._rounds += 1
        if self._rounds < cfg.max_align_rounds:
            self._state = HomeState.TO_ENTRY  # 고친 위치로 입구 앞에 다시 간다
            return _stop("realign")
        if abs(pose.y) <= cfg.max_dock_lateral_m and pose.x < 0:
            self._state = HomeState.DOCK  # 남은 좌우는 들어가면서 옆걸음으로 맞춘다
            return _stop("dock")
        return self._finish(HomeState.LOST, "cannot_align")

    def _search(self, pose: Pose, last_fix_at: float, now: float) -> HomeCommand:
        cfg = self._cfg
        if last_fix_at >= self._phase_from:
            self._state = HomeState.SETTLE  # 찾았다 → 서서 다시 잰다
            self._phase_from = now
            return _stop("found")
        if (now - self._phase_from) * cfg.search_radps >= 2 * math.pi:
            return self._finish(HomeState.LOST, "not_found")
        return HomeCommand(0.0, 0.0, self._search_sign * cfg.search_radps, "search")

    def _dock(self, pose: Pose, last_fix_at: float, now: float) -> HomeCommand:
        # 집 안쪽은 벽이라 장애물 판단을 하지 않는다. 대신 아주 천천히, 마커를 보면서 간다.
        cfg = self._cfg
        remaining = -pose.x
        if remaining <= cfg.forward_tolerance_m:
            return self._finish(HomeState.DOCKED, "docked")
        fix_age = now - last_fix_at
        if remaining > cfg.max_blind_m:
            if fix_age > cfg.lost_timeout_s:
                return self._finish(HomeState.LOST, "marker_lost")
            if fix_age > cfg.fix_max_age_s:
                return _stop("wait_marker")
        side = _clip(-cfg.side_gain * pose.y, cfg.dock_side_mps)
        angular = _clip(-cfg.turn_gain * wrap_angle(pose.theta), cfg.max_angular_radps)
        speed = min(cfg.dock_mps, remaining / 0.5)  # 마지막 몇 cm는 더 천천히
        speed = max(speed, cfg.forward_tolerance_m)
        return HomeCommand(speed, side, angular, "dock")

    # ---------- 도움 함수 ----------

    def _begin_search(self, now: float, sign: float) -> None:
        self._state = HomeState.SEARCH
        self._phase_from = now
        self._search_sign = sign

    def _turn(self, angle_rad: float) -> float:
        limit = self._cfg.max_angular_radps
        return _clip(self._cfg.turn_gain * angle_rad, limit)

    def _finish(self, state: HomeState, reason: str) -> HomeCommand:
        self._state = state
        self._finish_reason = reason
        return _stop(reason)


def exit_motions(config: HomeConfig, turn_speed_rad_s: float) -> list[Motion]:
    """집에서 나오는 움직임: 뒤로 exit_m → 제자리 180° (앞이 방 쪽을 보게)."""
    if turn_speed_rad_s <= 0:
        raise ValueError("turn_speed_rad_s must be positive")
    back = Motion(
        MotionKind.BACKWARD,
        -EXIT_SPEED_MPS,
        0.0,
        config.exit_m / EXIT_SPEED_MPS,
        "집에서 나와요",
    )
    turn = Motion(MotionKind.TURN, 0.0, turn_speed_rad_s, math.pi / turn_speed_rad_s, "방을 봐요")
    return [back, turn]


def finish_message(reason: str) -> str:
    """돌아가기가 끝났을 때 폰에 보여 줄 말."""
    return {
        "docked": "집에 도착했어요",
        "not_found": "집을 못 찾았어요. 집 마커가 보이는지 확인해 주세요",
        "marker_lost": "집 마커를 놓쳐서 멈췄어요",
        "cannot_align": "집 입구에 못 맞췄어요",
        "obstacle": "앞이 막혀 집에 못 갔어요",
        "time_limit": "집에 가는 데 너무 오래 걸려 멈췄어요",
        "stopped": "멈췄어요",
    }.get(reason, f"집에 못 갔어요 ({reason})")
