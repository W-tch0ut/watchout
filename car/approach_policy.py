"""사람을 찾아 다가가는 주행 판단.

모터에 접근하지 않는다. 사람 후보(PersonTarget)와 장애물 거리(ObstacleReading)를 받아
"앞쪽 속도(m/s), 회전 속도(rad/s), 이유"만 돌려준다. 실제 차 연결은 car/approach_node.py가 한다.

판단 순서 (위에서부터)
1. 사람이 멈춤을 눌렀다 / 시작 전 / 도착했다 / 놓쳤다 → 멈춤
2. 최대 주행 시간이 지났다 → 멈춤
3. 장애물 거리 값이 없다(카메라 끊김) → 멈춤 (회전도 안 함)
4. 사람이 안 보인다 → 잠깐 기다리고, 마지막으로 본 쪽으로 천천히 돌며 찾고, 못 찾으면 멈춤
5. 사람 방향이 많이 틀어졌다 → 제자리에서 돌기
6. 사람 거리를 모른다(약 2m보다 멂) → 방향만 맞추기, 또는 drive_without_distance면 앞으로 가기
7. 도착 거리 안 → 도착 (다시 start()할 때까지 멈춤)
8. 그 밖 → 다가가기. 가까울수록 느리게, 앞에 장애물이 있으면 StopPolicy가 줄이거나 멈춤
9. 앞이 장애물로 막혔고 사람이 그 뒤에 있다 → 옆걸음으로 비켜 간 뒤 다시 다가가기 (#94)
   옆걸음 중에는 사람이 잠깐 안 보여도 옆걸음을 마친다. 비킬 곳이 없으면 멈춤 (blocked)
10. 가까이 보이던 옆 장애물이 시야 밖(차 옆)으로 사라졌으면, 그것을 지날 때까지 그쪽으로
    꺾거나 옆걸음하지 않는다. 그쪽으로 많이 돌아야 하면 먼저 곧장 지나간다 (pass_by) (#97)
    keep_going_s가 있으면 놓친 뒤 그 시간 동안은 곧장 간다(앞 장애물에서는 멈춤, 도착은 11번만).
    한 번도 못 본 사람은 놓친 것이 아니라서 곧장 가지 않는다
11. 사람 바로 앞에서 다리만 보여 사람을 놓쳤어도, 마지막으로 본 사람과 앞 장애물이 모두
    가까우면 도착으로 본다 (#97)
12. 팔 높이에 걸린 머리 위 장애물은 시야 위로 사라져도 기억해서 앞 장애물로 본다.
    그래서 멈추고 옆걸음으로 비켜 간다 (#104)

ROS 규칙: 회전 속도 +는 왼쪽(반시계), 옆 속도 +는 왼쪽.
사람 방향(bearing) +는 오른쪽이라 부호가 반대다.
누가 주인인지는 여기서 정하지 않는다. TargetSelector를 바꿔 끼워 정한다 (#84).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

from car.obstacle_sensor import ObstacleReading
from car.overhead_memory import DeadReckoning, OverheadMemory
from car.person_target import PersonTarget
from car.side_memory import SideMemory
from car.sidestep import Side, Sidestep
from car.stop_policy import Reason, StopPolicy

# 사람 앞 이 거리에서 멈춘다. 2단계 멈춤 거리(40cm)보다 멀어서 장애물 멈춤과 겹치지 않는다.
# 0.60은 너무 멀다는 사용자 의견으로 0.50 (2026-12-04 실물, 빛 찾고 다가가기).
DEFAULT_ARRIVE_DISTANCE_M = 0.50
# 이 거리부터 속도를 줄인다 (카메라·멈춤이 늦어 사람 앞을 지나치지 않게). 1m부터 30%까지 줄이면
# 빛을 찾은 뒤(사람이 보통 1~2m 앞) 거의 내내 느렸다 → 0.8m부터, 최소 50%.
DEFAULT_SLOW_DISTANCE_M = 0.80
DEFAULT_MIN_APPROACH_RATIO = 0.5
# 2026-11-30 바닥 시험(#97): 0.30m/s에서 물병 옆걸음·사람 앞 도착 성공.
# 2026-12-04 사용자 결정으로 0.40 (문제가 생기면 낮춘다).
DEFAULT_MAX_LINEAR_MPS = 0.40
# 사람 다가가기 속도 상한. 하드웨어 한계가 아니라 집 안 안전을 위해 우리가 정한 값이다.
MAX_APPROACH_SPEED_MPS = 0.50
# 차 노드의 "이리 와"는 상한으로 간다: 시연이 길면 지루하다
# (2026-12-08 사용자 결정, 시연장은 넓고 안전)
CAR_NODE_LINEAR_MPS = MAX_APPROACH_SPEED_MPS
# 집 안 시험용 회전 속도 상한 (약 34도/초)
MAX_ALLOWED_ANGULAR_RADPS = 0.6
DEFAULT_MAX_ANGULAR_RADPS = 0.6
# 방향 오차 1 rad당 회전 속도
DEFAULT_TURN_GAIN = 1.5
# 방향이 이보다 틀어지면 앞으로 가지 않고 제자리에서 돈다.
DEFAULT_TURN_IN_PLACE_RAD = math.radians(20)
# 방향 오차가 이보다 작으면 돌지 않는다 (좌우로 흔들리지 않게).
DEFAULT_ALIGNED_RAD = math.radians(4)
DEFAULT_SEARCH_ANGULAR_RADPS = 0.3
# 사람이 이 시간만큼 안 보이면 찾기 시작한다 (한두 장 놓친 것은 기다린다).
DEFAULT_LOST_WAIT_S = 0.5
# 이 시간 동안 찾아도 없으면 멈춘다.
DEFAULT_SEARCH_TIMEOUT_S = 10.0
# 사람 후보가 이보다 오래되면 쓰지 않는다.
DEFAULT_TARGET_MAX_AGE_S = 0.5
DEFAULT_MAX_RUN_S = 30.0
# 사람이 장애물보다 이만큼 이상 멀어야 "장애물 뒤에 있다"고 보고 비켜 간다.
# 가까우면 그 장애물이 사람 발일 수 있다.
DEFAULT_BEHIND_MARGIN_M = 0.20
# 한 번 다가가는 동안 옆걸음 횟수 상한. 같은 곳에서 왔다 갔다 하지 않게 한다.
DEFAULT_MAX_SIDESTEPS = 3
# 사람을 놓쳤을 때, 마지막으로 본 사람과 앞 장애물(사람 다리)이 모두 이 거리 안이면 도착으로 본다.
# 60~65cm에서는 다리만 보여 사람 인식이 들락날락했다 (#97).
DEFAULT_CLOSE_ARRIVE_M = 0.70


class TargetSelector(ABC):
    """여러 사람 중 다가갈 한 명을 고른다. 나중에 워치 신호로 주인을 고르는 방식으로 바꿔 끼운다."""

    @abstractmethod
    def select(self, targets: Sequence[PersonTarget]) -> PersonTarget | None: ...

    def reset(self) -> None:  # noqa: B027 - 기억이 없는 고르기는 할 일이 없다
        """새 다가가기를 시작할 때 부른다. 기억이 있는 고르기만 지운다."""


class NearestPersonSelector(TargetSelector):
    """거리를 아는 사람 중 가장 가까운 사람. 아무도 거리를 모르면 상자가 가장 큰 사람."""

    def select(self, targets: Sequence[PersonTarget]) -> PersonTarget | None:
        if not targets:
            return None
        measured = [t for t in targets if t.distance_m is not None]
        if measured:
            return min(measured, key=lambda t: t.distance_m)
        return max(targets, key=lambda t: t.box.height)


# 주인 한 사람만 따라가기 (OwnerLockSelector). 2026-12-09 실물: 빛으로 주인 쪽을 보고 다가가는데
# 더 가까이 지나가던 사람을 따라가 긴급 정지했다.
# 처음 고를 사람: 정면 이 각도 안 (빛으로 주인 쪽을 보고 선 뒤라 주인은 정면, 시험 도구와 같은 값)
DEFAULT_LOCK_CONE_RAD = math.radians(15.0)
# 그다음은 지난번 고른 사람과 방향이 이만큼 안, 거리가 이만큼 안인 사람만 같은 사람으로 본다.
# 사람 찾기는 1초에 약 5~10번이고 차는 최대 0.6rad/s로 돌아 한 번에 약 3~7°씩 바뀐다
DEFAULT_LOCK_GATE_RAD = math.radians(12.0)
DEFAULT_LOCK_GATE_M = 0.8
# 주인을 놓친 사진 하나마다 방향 범위를 이만큼 넓힌다 (차가 돌며 찾는 동안 방향이 바뀜), 최대값까지
DEFAULT_LOCK_WIDEN_RAD = math.radians(4.0)
DEFAULT_LOCK_GATE_MAX_RAD = math.radians(30.0)


class OwnerLockSelector(TargetSelector):
    """처음에는 정면 가까이의 사람을 고르고, 그다음부터는 그 사람만 따라간다.

    다른 사람이 더 가까이 와도 바꾸지 않는다. 같은 사람인지는 지난번과 방향·거리가 가까운지로 본다
    (거리를 모르면 방향만). 아무도 맞지 않으면 None이라 다가가기는 놓친 것으로 다룬다.
    """

    def __init__(
        self,
        cone_rad: float = DEFAULT_LOCK_CONE_RAD,
        gate_rad: float = DEFAULT_LOCK_GATE_RAD,
        gate_m: float = DEFAULT_LOCK_GATE_M,
        widen_rad: float = DEFAULT_LOCK_WIDEN_RAD,
        gate_max_rad: float = DEFAULT_LOCK_GATE_MAX_RAD,
    ) -> None:
        self._cone = cone_rad
        self._gate = gate_rad
        self._gate_m = gate_m
        self._widen = widen_rad
        self._gate_max = gate_max_rad
        self._owner: PersonTarget | None = None
        self._misses = 0

    def reset(self) -> None:
        self._owner = None
        self._misses = 0

    def select(self, targets: Sequence[PersonTarget]) -> PersonTarget | None:
        chosen = self._first(targets) if self._owner is None else self._same(targets)
        if chosen is None:
            self._misses += 1
            return None
        self._owner, self._misses = chosen, 0
        return chosen

    def _first(self, targets: Sequence[PersonTarget]) -> PersonTarget | None:
        ahead = [t for t in targets if abs(t.bearing_rad) <= self._cone]
        return min(ahead, key=lambda t: abs(t.bearing_rad), default=None)

    def _same(self, targets: Sequence[PersonTarget]) -> PersonTarget | None:
        owner = self._owner
        assert owner is not None
        gate = min(self._gate_max, self._gate + self._misses * self._widen)

        def close(t: PersonTarget) -> bool:
            if abs(t.bearing_rad - owner.bearing_rad) > gate:
                return False
            if t.distance_m is None or owner.distance_m is None:
                return True
            return abs(t.distance_m - owner.distance_m) <= self._gate_m

        matches = [t for t in targets if close(t)]
        return min(matches, key=lambda t: abs(t.bearing_rad - owner.bearing_rad), default=None)


@dataclass(frozen=True)
class ApproachConfig:
    arrive_distance_m: float = DEFAULT_ARRIVE_DISTANCE_M
    slow_distance_m: float = DEFAULT_SLOW_DISTANCE_M
    min_approach_ratio: float = DEFAULT_MIN_APPROACH_RATIO
    max_linear_mps: float = DEFAULT_MAX_LINEAR_MPS
    max_angular_radps: float = DEFAULT_MAX_ANGULAR_RADPS
    turn_gain: float = DEFAULT_TURN_GAIN
    turn_in_place_rad: float = DEFAULT_TURN_IN_PLACE_RAD
    aligned_rad: float = DEFAULT_ALIGNED_RAD
    search_angular_radps: float = DEFAULT_SEARCH_ANGULAR_RADPS
    lost_wait_s: float = DEFAULT_LOST_WAIT_S
    search_timeout_s: float = DEFAULT_SEARCH_TIMEOUT_S
    target_max_age_s: float = DEFAULT_TARGET_MAX_AGE_S
    max_run_s: float = DEFAULT_MAX_RUN_S
    behind_margin_m: float = DEFAULT_BEHIND_MARGIN_M
    max_sidesteps: int = DEFAULT_MAX_SIDESTEPS
    close_arrive_m: float = DEFAULT_CLOSE_ARRIVE_M
    # 거리를 몰라도(깊이 카메라는 약 2m 안만 잼) 방향이 맞으면 앞으로 간다. 멈춤은 앞 장애물 판단과
    # 가까워져 잰 거리로 한다. 끄면 거리를 알 때까지 방향만 맞춘다 (차 노드는 켬, 2026-12-08)
    drive_without_distance: bool = False
    # 사람을 놓쳐도 이 시간 동안은 곧장 간다 (0이면 끔). 빛으로 주인 쪽을 보고 선 뒤라 앞이 맞다.
    # 앉은 사람은 낮은 차 카메라에 다리·가구만 보여 1~2m에서 자주 놓친다 (2026-12-08 실물)
    keep_going_s: float = 0.0

    def __post_init__(self) -> None:
        if self.close_arrive_m < self.arrive_distance_m:
            raise ValueError("close_arrive_m must not be shorter than arrive_distance_m")
        if self.behind_margin_m < 0 or self.max_sidesteps < 0:
            raise ValueError("behind_margin_m and max_sidesteps must not be negative")
        if not 0 < self.arrive_distance_m < self.slow_distance_m:
            raise ValueError("need 0 < arrive_distance_m < slow_distance_m")
        if not 0 < self.min_approach_ratio <= 1:
            raise ValueError("min_approach_ratio must be in (0, 1]")
        if not 0 < self.max_linear_mps <= MAX_APPROACH_SPEED_MPS:
            raise ValueError(f"max_linear_mps must be in (0, {MAX_APPROACH_SPEED_MPS}]")
        if not 0 < self.max_angular_radps <= MAX_ALLOWED_ANGULAR_RADPS:
            raise ValueError(f"max_angular_radps must be in (0, {MAX_ALLOWED_ANGULAR_RADPS}]")
        if not 0 < self.search_angular_radps <= self.max_angular_radps:
            raise ValueError("search_angular_radps must be in (0, max_angular_radps]")
        if not 0 <= self.aligned_rad < self.turn_in_place_rad:
            raise ValueError("need 0 <= aligned_rad < turn_in_place_rad")
        positives = (
            self.turn_gain,
            self.lost_wait_s,
            self.search_timeout_s,
            self.target_max_age_s,
            self.max_run_s,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("gain, wait, timeout and age settings must be positive")
        if self.keep_going_s < 0:
            raise ValueError("keep_going_s must not be negative")
        if self.search_timeout_s <= self.lost_wait_s:
            raise ValueError("search_timeout_s must be longer than lost_wait_s")


class ApproachState(Enum):
    IDLE = "idle"
    DRIVING = "driving"
    USER_STOP = "user_stop"
    TIME_LIMIT = "time_limit"
    ARRIVED = "arrived"
    LOST = "lost"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class ApproachCommand:
    linear_mps: float
    angular_radps: float
    reason: str
    side_mps: float = 0.0
    """옆 속도 (ROS linear.y, + 왼쪽). 옆걸음 중에만 0이 아니다."""

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.angular_radps == 0.0 and self.side_mps == 0.0


def _stop(reason: str) -> ApproachCommand:
    return ApproachCommand(0.0, 0.0, reason)


# 다가가기가 끝난 까닭 → 폰에 보낼 status (state, msg). 차 노드가 쓴다.
_FINISH_STATUS = {
    ApproachState.ARRIVED: ("arrived", "사용자 앞에 왔어요"),
    ApproachState.BLOCKED: ("stopped", "앞이 막혀 멈췄어요"),
    ApproachState.LOST: ("idle", "사람을 못 찾아 멈췄어요"),
    ApproachState.TIME_LIMIT: ("idle", "시간이 다 돼 멈췄어요"),
}


def finish_status(state: ApproachState) -> tuple[str, str]:
    """끝난 다가가기의 status. 멈춤 명령(USER_STOP)은 멈춤 쪽이 따로 답한다."""
    return _FINISH_STATUS.get(state, ("idle", "대기 중"))


class PersonApproach:
    def __init__(
        self,
        config: ApproachConfig | None = None,
        selector: TargetSelector | None = None,
        stop_policy: StopPolicy | None = None,
        sidestep: Sidestep | None = None,
        side_memory: SideMemory | None = None,
        overhead_memory: OverheadMemory | None = None,
    ) -> None:
        self._cfg = config or ApproachConfig()
        self._selector = selector or NearestPersonSelector()
        self._stop_policy = stop_policy or StopPolicy()
        self._sidestep = sidestep or Sidestep()
        self._side_memory = side_memory or SideMemory()
        self._overhead = overhead_memory or OverheadMemory()
        self._state = ApproachState.IDLE
        self._started_at = 0.0
        self._last_seen_at = 0.0
        # 이번 다가가기에서 사람을 한 번이라도 봤나. 못 봤으면 '놓친' 것이 아니라 곧장 가지 않는다
        self._seen_person = False
        self._last_bearing = 0.0
        self._last_distance: float | None = None
        self._sidesteps = 0
        # 움직인 만큼 어림: 보낸 속도 x 시간 (앞·옆·회전)
        self._odom = DeadReckoning()
        self._last_update: float | None = None
        self._last_command = _stop("idle")

    @property
    def state(self) -> ApproachState:
        return self._state

    def start(self, now: float) -> None:
        self._stop_policy.reset()
        self._sidestep.cancel()
        self._state = ApproachState.DRIVING
        self._started_at = now
        self._selector.reset()
        self._last_seen_at = now
        self._seen_person = False
        self._last_bearing = 0.0
        self._last_distance = None
        self._sidesteps = 0
        self._side_memory.reset()
        self._overhead.reset()
        self._odom.reset()
        self._last_update = None
        self._last_command = _stop("idle")

    def stop(self) -> None:
        """사람이 누르는 멈춤. 다시 start()할 때까지 움직이지 않는다."""
        self._sidestep.cancel()
        self._state = ApproachState.USER_STOP

    def update(
        self,
        targets: Sequence[PersonTarget],
        obstacle: ObstacleReading | None,
        now: float,
    ) -> ApproachCommand:
        if self._last_update is not None:
            last = self._last_command
            self._odom.advance(
                last.linear_mps, last.side_mps, last.angular_radps, now - self._last_update
            )
        self._last_update = now
        command = self._decide(targets, self._with_overhead(obstacle), now)
        self._last_command = command
        return command

    def _with_overhead(self, obstacle: ObstacleReading | None) -> ObstacleReading | None:
        """기억한 머리 위 장애물이 길 위에 있으면, 그 거리를 앞(가운데) 장애물로 넣는다."""
        if obstacle is None:
            return None
        pose = self._odom.pose
        self._overhead.observe(obstacle.overhead, pose)
        ahead = self._overhead.distance_ahead(pose)
        if ahead is None or (obstacle.center_m is not None and obstacle.center_m <= ahead):
            return obstacle
        return replace(obstacle, center_m=ahead)

    def _decide(
        self,
        targets: Sequence[PersonTarget],
        obstacle: ObstacleReading | None,
        now: float,
    ) -> ApproachCommand:
        cfg = self._cfg
        if self._state is not ApproachState.DRIVING:
            return _stop(self._state.value)
        if now - self._started_at > cfg.max_run_s:
            self._state = ApproachState.TIME_LIMIT
            return _stop(self._state.value)
        obstacle_decision = self._stop_policy.decide(obstacle, now)
        if obstacle_decision.reason is Reason.NO_DATA or obstacle is None:
            # 비키는 중이면 선 동안은 비킨 거리에 넣지 않는다 (끊긴 뒤 바로 포기했음, 2026-12-09)
            self._sidestep.pause(now)
            return _stop(Reason.NO_DATA.value)
        self._side_memory.observe(obstacle, self._odom.traveled_m)
        if self._sidestep.active:
            side_speed = self._sidestep.update(obstacle, now)
            if side_speed is not None:
                return ApproachCommand(0.0, 0.0, "sidestep", side_mps=side_speed)
            if self._sidestep.blocked:
                return self._give_up()
            # 장애물이 앞에서 옆으로 빠졌다. 사각지대로 들어간 것이 아니므로 기억을 지운다.
            self._stop_policy.reset()
            obstacle_decision = self._stop_policy.decide(obstacle, now)

        fresh = [t for t in targets if now - t.stamp <= cfg.target_max_age_s]
        target = self._selector.select(fresh)
        if target is None:
            return self._search(obstacle, obstacle_decision.ratio, now)

        self._last_seen_at = now
        self._seen_person = True
        self._last_bearing = target.bearing_rad
        self._last_distance = target.distance_m
        wanted = self._turn_toward(target.bearing_rad)
        angular = self._allowed_turn(wanted)
        if abs(target.bearing_rad) > cfg.turn_in_place_rad:
            if angular == 0.0 and wanted != 0.0:
                return self._pass_by(obstacle_decision.ratio)
            return ApproachCommand(0.0, angular, "turn")
        if target.distance_m is None:
            if not cfg.drive_without_distance:
                return ApproachCommand(0.0, angular, "no_distance")
            linear = cfg.max_linear_mps * obstacle_decision.ratio
            return ApproachCommand(linear, angular, "far")
        if target.distance_m <= cfg.arrive_distance_m:
            self._state = ApproachState.ARRIVED
            return _stop(self._state.value)

        if self._should_sidestep(obstacle, obstacle_decision.reason, target.distance_m):
            return self._begin_sidestep(obstacle, target.bearing_rad, now)
        approach_ratio = self._approach_ratio(target.distance_m)
        if obstacle_decision.ratio < approach_ratio:
            linear = cfg.max_linear_mps * obstacle_decision.ratio
            return ApproachCommand(linear, angular, obstacle_decision.reason.value)
        return ApproachCommand(cfg.max_linear_mps * approach_ratio, angular, "approach")

    def _should_sidestep(
        self, obstacle: ObstacleReading, reason: Reason, person_distance_m: float
    ) -> bool:
        if reason is not Reason.OBSTACLE or obstacle.center_m is None:
            return False
        return person_distance_m >= obstacle.center_m + self._cfg.behind_margin_m

    def _begin_sidestep(
        self, obstacle: ObstacleReading, bearing: float, now: float
    ) -> ApproachCommand:
        if self._sidesteps >= self._cfg.max_sidesteps:
            return self._give_up()
        # 비슷하게 비었으면 사람 쪽으로 비킨다. 사람 방향 +는 오른쪽.
        prefer = Side.RIGHT if bearing > 0 else Side.LEFT
        blocked = self._side_memory.blocked_sides(self._odom.traveled_m)
        if not self._sidestep.begin(obstacle, prefer, now, blocked=blocked):
            return self._give_up()
        self._sidesteps += 1
        side_speed = self._sidestep.update(obstacle, now) or 0.0
        return ApproachCommand(0.0, 0.0, "sidestep", side_mps=side_speed)

    def _give_up(self) -> ApproachCommand:
        self._state = ApproachState.BLOCKED
        return _stop(self._state.value)

    def _pass_by(self, obstacle_ratio: float) -> ApproachCommand:
        """돌아야 할 쪽 옆에 장애물이 있다: 돌지 않고 천천히 곧장 가서 먼저 지나간다."""
        cfg = self._cfg
        linear = cfg.max_linear_mps * min(cfg.min_approach_ratio, obstacle_ratio)
        return ApproachCommand(linear, 0.0, "pass_by")

    def _allowed_turn(self, angular: float) -> float:
        """차 옆에 장애물이 있는 쪽으로는 돌지 않는다.

        회전 +는 왼쪽이라 Side.LEFT.value(+1)와 부호가 같다.
        """
        for side in self._side_memory.blocked_sides(self._odom.traveled_m):
            if angular * side.value > 0:
                return 0.0
        return angular

    def _is_close_arrival(self, obstacle: ObstacleReading) -> bool:
        close = self._cfg.close_arrive_m
        return (
            self._last_distance is not None
            and self._last_distance <= close
            and obstacle.center_m is not None
            and obstacle.center_m <= close
        )

    def _search(self, obstacle: ObstacleReading, ratio: float, now: float) -> ApproachCommand:
        cfg = self._cfg
        if self._is_close_arrival(obstacle):
            self._state = ApproachState.ARRIVED
            return _stop(self._state.value)
        lost_for = now - self._last_seen_at
        # 한 번도 못 본 사람 쪽으로 곧장 가면 앞의 가구 등에 돌진한다 (2026-12-09 실물)
        if self._seen_person and lost_for <= cfg.keep_going_s:
            return self._keep_going(obstacle, ratio)
        if lost_for < cfg.lost_wait_s:
            return _stop("wait")
        if lost_for > cfg.search_timeout_s:
            self._state = ApproachState.LOST
            return _stop(self._state.value)
        # 마지막으로 본 쪽으로 돈다. 사람 방향 +(오른쪽) → 회전 -(시계).
        direction = -1.0 if self._last_bearing > 0 else 1.0
        angular = self._allowed_turn(direction * cfg.search_angular_radps)
        return ApproachCommand(0.0, angular, "search")

    def _keep_going(self, obstacle: ObstacleReading, ratio: float) -> ApproachCommand:
        """사람을 잠깐 놓쳤다: 돌지 않고 곧장 간다. 앞 장애물은 StopPolicy대로 줄이고 멈춘다.

        앞이 가깝다고 도착으로 보지 않는다: 도착은 사람을 가까이서 본 뒤에만(_is_close_arrival).
        멀리서 놓친 뒤 앞에 보인 것은 사람 앞 가구일 수 있다 (2026-12-09 실물: 1.1m 앞에 섬)
        """
        if ratio <= 0.0:
            return _stop("keep_going_blocked")
        return ApproachCommand(self._cfg.max_linear_mps * ratio, 0.0, "keep_going")

    def _turn_toward(self, bearing: float) -> float:
        cfg = self._cfg
        if abs(bearing) < cfg.aligned_rad:
            return 0.0
        angular = -cfg.turn_gain * bearing
        return max(-cfg.max_angular_radps, min(cfg.max_angular_radps, angular))

    def _approach_ratio(self, distance: float) -> float:
        cfg = self._cfg
        if distance >= cfg.slow_distance_m:
            return 1.0
        span = cfg.slow_distance_m - cfg.arrive_distance_m
        progress = (distance - cfg.arrive_distance_m) / span
        return cfg.min_approach_ratio + (1.0 - cfg.min_approach_ratio) * progress
