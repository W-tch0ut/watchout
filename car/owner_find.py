"""가져오기 4단계: 물건을 든 채로 주인(워치 빛 신호)을 찾아 다가가기 (#136).

워치는 "이리 와" 때 화면을 1초에 2번 깜빡인다 (#102 BeaconBlinker). 팔 손목 카메라로 이 빛을
찾으면(성완님 arm/vision/beacon.py find_beacon) 그쪽이 주인이다.

1. 둘러보기: 팔을 high_wide(손목 카메라를 가장 높이, 가로 화면, 정면)로 들고,
   차 방향(0°, 120°, 240°)마다 받침 0° → +60° → -60° 아홉 곳을 본다 (object_search와 같은 길).
   한 곳에서 0.5초 기다린 뒤 1.2초 동안 사진을 모아 빛을 찾는다 (find_beacon은 1초에 8장 이상 필요).
2. 빛을 찾으면: 팔은 든 채로 받침만 가운데(0°)로 돌리고, 차를 빛 쪽으로 돌린다(5°보다 틀어졌을 때).
3. 다시 보기(VERIFY): 손목 카메라로 빛이 정말 정면에 있는지 본다. 시간×속도 회전은 덜 돌거나
   더 돌 수 있어서, 엉뚱한 사람에게 가지 않게 확인한다 (2026-12-04 실물: 다른 사람에게 감).
   5°보다 어긋나 있으면 그만큼 더 돌고 다시 본다(최대 max_rechecks번).
   돈 뒤 처음 다시 볼 때 빛이 없으면 잘못 본 것(워치가 아닌 다른 깜빡임)으로 보고 남은 곳을 계속
   둘러본다 (2026-12-04 실물: 5픽셀짜리 다른 깜빡임을 빛으로 착각). 한 번이라도 다시 보기에서
   빛을 봤으면(두 번 본 빛) 그 뒤에 안 보이는 건 꺼진 것으로 보고 지금 방향을 믿는다.
   정면(받침 0°, 5° 안)에서 찾아 돌 필요가 없어도 그 자리에서 한 번 더 본다 (2026-12-07 실물:
   창문·전등 쪽 깜빡임을 정면에서 한 번 보고 바로 다가가 엉뚱하게 움직였다).
4. 정면이 맞으면: 팔을 carry(달려도 35cm 안)로 내리고 차 노드 approach(정면의 사람 앞 0.50m까지,
   장애물 규칙 그대로)로 다가간다.
   집(주차 자리)에 있으면 차 뒤는 벽이라 차를 돌리지 않고 앞쪽 세 곳만 본다(받침 0°·+60°·-60°,
   약 186°, `config_for_place`, #208 2026-12-08 사용자 결정).
5. 아홉 곳 다 봐도 빛이 없으면: fallback_to_person이면 그냥 가장 가까운 사람에게 간다
   (주인이 아닐 수 있다 → 결과에 by_beacon=False). 아니면 not_found.
   이리 와(car.owner_call)는 끈다: 아무에게도 가지 않고 알린다 (2026-12-10 사용자 결정).
물건을 들고 있으니 끝나도 팔을 접지 않고 carry로 둔다 (건네기는 5단계, 성완님).
이리 와(car.owner_call)는 물건이 없으니 끝나면 rest_pose="fold"로 접는다. 다가갈 때는 팔을 접지 않고
든 채 손목 카메라로 빛을 확인한 사람을 보며 간다(approach_arm_up, car.owner_approach, 2026-12-10).

이 모듈은 "다음에 무엇을 할지"만 정한다 (object_search·fall_flow와 같은 방식).
실행하는 쪽: next_action() 실행 → action_done() (실패면 action_failed()),
보는 중(observing)이면 observe_s 동안 사진을 모아 find_beacon → beacon_seen(각도 또는 None).

시간: 워치 빛은 20초 뒤 저절로 꺼진다. 아홉 곳을 다 보는 데 약 50초라 빠듯하다.
4단계를 시작할 때 워치 빛을 켜는 신호(폰 → 워치)는 SW팀과 아직 정하지 않았다.

각도: 받침·차 회전·빛 방향 모두 왼쪽 +.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from enum import Enum

from car.object_search import SEARCH_POSE, Action, ActionKind, View, plan_moves

CARRY_POSE = "carry"
# 손목 카메라 화면이 좌우로 약 66°라 받침 ±60°면 앞쪽 약 180°. 0·±60°만 보면 두 화면 가장자리가
# 만나는 약 30° 언저리를 놓쳐(2026-12-11 빛, 2026-12-14 인형) ±30°도 본다.
DEFAULT_PANS_DEG = (0.0, 30.0, 60.0, -30.0, -60.0)
# 손목을 위로 15°: 정면(0°)은 서 있는 사람의 손목 높이까지만 보여 차 카메라와 별 차이가 없었다
# (2026-12-04 사용자 의견). 바닥 쪽은 차 카메라가 본다. 2m 앞에서 바닥 약 0.1m~2.2m 높이를 본다.
DEFAULT_TILT_DEG = 15.0
# 한 방향에서 받침 ±60°로 약 186°를 봐서, 반 바퀴씩 두 방향이면 차 바로 옆(90°)이 겨우
# 맞닿아 놓쳤다 (2026-12-04 실물, 옆에 둔 빛). 120°씩 세 방향이면 이웃 방향과 약 66° 겹쳐
# 시간×속도 회전이 조금 덜 돌아도 빈 곳이 안 생긴다.
DEFAULT_CAR_TURN_DEG = 120.0
DEFAULT_CAR_TURNS = 2
DEFAULT_SETTLE_S = 0.5
DEFAULT_OBSERVE_S = 1.2
DEFAULT_MIN_TURN_DEG = 5.0
DEFAULT_MAX_RUN_S = 120.0  # 3방향 9곳 둘러보기만 약 50초 (2026-12-04 실물)
DEFAULT_MAX_RECHECKS = 2


class OwnerStage(Enum):
    SCAN = "scan"
    VERIFY = "verify"
    """빛 쪽으로 돈 뒤 빛이 정면에 있는지 다시 보는 중."""
    APPROACH = "approach"
    DONE = "done"
    STOPPED = "stopped"


_ACTIVE = (OwnerStage.SCAN, OwnerStage.VERIFY, OwnerStage.APPROACH)


@dataclass(frozen=True)
class OwnerFindConfig:
    pans_deg: tuple[float, ...] = DEFAULT_PANS_DEG
    tilt_deg: float = DEFAULT_TILT_DEG
    car_turn_deg: float = DEFAULT_CAR_TURN_DEG
    car_turns: int = DEFAULT_CAR_TURNS
    settle_s: float = DEFAULT_SETTLE_S
    observe_s: float = DEFAULT_OBSERVE_S
    min_turn_deg: float = DEFAULT_MIN_TURN_DEG
    fallback_to_person: bool = True
    rest_pose: str = CARRY_POSE
    """다가가기 전·끝난 뒤 팔 자세. 가져오기는 물건을 들고 있어 carry, 이리 와는 fold."""
    approach_arm_up: bool = False
    """True면 다가가기 전에 팔을 rest_pose로 내리지 않는다 (팔을 든 채 다가감, 이리 와)."""
    max_run_s: float = DEFAULT_MAX_RUN_S
    max_rechecks: int = DEFAULT_MAX_RECHECKS
    """빛 쪽으로 돈 뒤 어긋나 있으면 더 돌고 다시 보는 최대 횟수."""

    def __post_init__(self) -> None:
        if not self.rest_pose:
            raise ValueError("rest_pose must be a pose name")
        if not self.pans_deg or self.car_turns < 0:
            raise ValueError("need at least one pan angle and car_turns >= 0")
        if self.max_rechecks < 0:
            raise ValueError("max_rechecks must be >= 0")
        if self.settle_s < 0 or self.observe_s <= 0 or self.max_run_s <= 0:
            raise ValueError("times must be positive")
        if self.min_turn_deg < 0:
            raise ValueError("min_turn_deg must be >= 0")

    def views(self) -> list[View]:
        """보는 순서: 차 방향마다 받침 각도 차례로 (손목은 늘 같은 각도)."""
        return [
            View(turn * self.car_turn_deg, pan, self.tilt_deg)
            for turn in range(self.car_turns + 1)
            for pan in self.pans_deg
        ]


def config_for_place(docked: bool, base: OwnerFindConfig | None = None) -> OwnerFindConfig:
    """집(주차 자리)이면 차를 돌리지 않고 앞만 본다 (뒤는 벽, #208). 아니면 세 방향(360°)."""
    base = base or OwnerFindConfig()
    return replace(base, car_turns=0) if docked else base


@dataclass(frozen=True)
class OwnerFindResult:
    found: bool
    """주인(또는 대신 가장 가까운 사람) 앞에 도착했는가."""
    reason: str
    """beacon · nearest_person · not_found · cannot_reach · time_limit"""
    by_beacon: bool = False
    bearing_deg: float | None = None
    """빛을 찾았을 때, 찾은 순간 차 기준 방향 (왼쪽 +)."""


class OwnerFind:
    """스레드 안전하지 않다. 실행하는 쪽이 lock으로 감싸서 쓴다."""

    def __init__(self, config: OwnerFindConfig | None = None) -> None:
        self._cfg = config or OwnerFindConfig()
        self._stage = OwnerStage.SCAN
        self._views: deque[View] = deque()
        self._view: View | None = None
        self._actions: deque[Action] = deque()
        self._observing = False
        self._observe_from = 0.0
        self._started_at = 0.0
        self._bearing: float | None = None
        self._by_beacon = False
        self._rechecks = 0
        self._result: OwnerFindResult | None = None

    @property
    def stage(self) -> OwnerStage:
        return self._stage

    @property
    def result(self) -> OwnerFindResult | None:
        return self._result

    @property
    def view(self) -> View | None:
        return self._view

    @property
    def by_beacon(self) -> bool:
        """지금 빛을 따라가는 중인가 (잘못 본 빛이면 다시 False)."""
        return self._by_beacon

    @property
    def observing(self) -> bool:
        return self._observing

    @property
    def observe_from(self) -> float:
        """이 시각부터 찍힌 사진만 모은다 (움직인 뒤 흔들림이 가라앉을 때까지 기다림)."""
        return self._observe_from

    @property
    def observe_s(self) -> float:
        return self._cfg.observe_s

    def start(self, now: float) -> None:
        self._views = deque(self._cfg.views())
        self._started_at = now
        self._stage = OwnerStage.SCAN
        self._result = None
        self._bearing = None
        self._by_beacon = False
        self._rechecks = 0
        first = self._views.popleft()
        moves = plan_moves(None, first)
        if not any(m.kind is ActionKind.ARM_PAN for m in moves):
            # 팔 드는 자세(high_wide)는 받침을 움직이지 않는다. 지난번 받침 각도가 남아 있으면
            # 엉뚱한 쪽을 정면으로 착각한다 (2026-12-10 실물: 팔 전원이 끊겨 60°에 남음)
            moves.insert(0, Action(ActionKind.ARM_PAN, first.pan_deg))
        self._actions = deque([Action(ActionKind.ARM_POSE, SEARCH_POSE), *moves])
        self._view = first
        self._observing = False

    def stop(self) -> None:
        self._actions.clear()
        self._observing = False
        self._stage = OwnerStage.STOPPED

    def next_action(self) -> Action | None:
        """지금 해야 할 일. 없으면(보는 중·끝남) None. action_done() 전까지 같은 일."""
        if self._stage not in _ACTIVE or self._observing:
            return None
        return self._actions[0] if self._actions else None

    def action_done(self, now: float) -> None:
        if self._stage not in _ACTIVE or not self._actions:
            return
        self._actions.popleft()
        if self._actions:
            return
        if self._stage is OwnerStage.APPROACH:
            reason = "beacon" if self._by_beacon else "nearest_person"
            self._finish(True, reason)
            return
        self._observing = True
        self._observe_from = now + self._cfg.settle_s

    def action_failed(self) -> None:
        """일이 실패했다 (다가가다 막힘·사람 놓침 등). 물건은 든 채로 끝낸다."""
        if self._stage in _ACTIVE:
            self._finish(False, "cannot_reach")

    def beacon_seen(self, angle_deg: float | None, now: float) -> OwnerStage:
        """한 곳에서 모은 사진으로 빛을 찾은 결과.

        angle_deg: 화면 가운데 기준 각도 (왼쪽 +). 못 찾으면 None.
        """
        if self._stage not in (OwnerStage.SCAN, OwnerStage.VERIFY) or not self._observing:
            return self._stage
        if now - self._started_at >= self._cfg.max_run_s:
            self._finish(False, "time_limit")
            return self._stage
        assert self._view is not None
        if self._stage is OwnerStage.VERIFY:
            self._verify(angle_deg, now)
            return self._stage
        if angle_deg is not None:
            self._bearing = self._view.pan_deg + angle_deg
            self._by_beacon = True
            self._face_beacon(now)
            return self._stage
        self._next_view(now)
        return self._stage

    def check_time(self, now: float) -> OwnerStage:
        """오래 걸리면 그만둔다 (실행하는 쪽이 가끔 부른다)."""
        if self._stage in _ACTIVE and now - self._started_at >= self._cfg.max_run_s:
            self._finish(False, "time_limit")
        return self._stage

    # ---------- 안쪽 ----------

    def _face_beacon(self, now: float) -> None:
        """팔은 든 채 받침만 가운데로, 차를 빛 쪽으로 돌린 뒤 다시 본다."""
        assert self._view is not None and self._bearing is not None
        moves = []
        if self._view.pan_deg != 0.0:
            moves.append(Action(ActionKind.ARM_PAN, 0.0))
        turn = self._bearing if abs(self._bearing) >= self._cfg.min_turn_deg else 0.0
        if turn:
            moves.append(Action(ActionKind.CAR_TURN, round(turn, 1)))
        # 이미 정면이어도(moves 없음) 그 자리에서 한 번 더 본다: 한 번 본 빛은 착각일 수 있다
        self._look_again(moves, turn, now)

    def _verify(self, angle_deg: float | None, now: float) -> None:
        """돈 뒤 다시 본 결과. 정면이면(또는 빛이 꺼졌으면) 다가가고, 어긋나면 더 돈다."""
        if angle_deg is None and self._rechecks == 0:
            # 돈 뒤 한 번도 다시 못 봤다 → 처음 본 것은 워치 빛이 아니었다
            self._bearing = None
            self._by_beacon = False
            self._stage = OwnerStage.SCAN
            self._next_view(now)
            return
        if angle_deg is None or abs(angle_deg) < self._cfg.min_turn_deg:
            self._go_to_owner(None)
            return
        if self._rechecks >= self._cfg.max_rechecks:
            self._go_to_owner(angle_deg)  # 마지막으로 본 쪽으로 돌고 그냥 간다
            return
        self._rechecks += 1
        turn = round(angle_deg, 1)
        self._look_again([Action(ActionKind.CAR_TURN, turn)], turn, now)

    def _next_view(self, now: float) -> None:
        """남은 곳으로 간다. 다 봤으면 가장 가까운 사람에게 가거나(fallback) not_found."""
        if self._views:
            nxt = self._views.popleft()
            self._actions = deque(plan_moves(self._view, nxt))
            self._view = nxt
            self._observing = not self._actions
            self._observe_from = now + self._cfg.settle_s
        elif self._cfg.fallback_to_person:
            self._go_to_owner(None)
        else:
            self._finish(False, "not_found")

    def _look_again(self, moves: list[Action], turn: float, now: float) -> None:
        assert self._view is not None
        self._view = View(self._view.car_heading_deg + turn, 0.0, self._view.tilt_deg)
        self._actions = deque(moves)
        self._observing = not moves  # 움직일 게 없으면 바로 다시 본다
        self._observe_from = now + self._cfg.settle_s
        self._stage = OwnerStage.VERIFY

    def _go_to_owner(self, turn: float | None) -> None:
        """팔을 rest_pose로 내리고 (turn이 있으면 그만큼 돌아) 정면의 사람에게 다가간다.

        approach_arm_up이면 팔은 든 채로 둔다 (손목 카메라로 보며 다가감).
        """
        moves = (
            [] if self._cfg.approach_arm_up else [Action(ActionKind.ARM_POSE, self._cfg.rest_pose)]
        )
        if turn is not None and abs(turn) >= self._cfg.min_turn_deg:
            moves.append(Action(ActionKind.CAR_TURN, round(turn, 1)))
        moves.append(Action(ActionKind.CAR_APPROACH))
        self._actions = deque(moves)
        self._observing = False
        self._stage = OwnerStage.APPROACH

    def _finish(self, found: bool, reason: str) -> None:
        self._result = OwnerFindResult(found, reason, self._by_beacon, self._bearing)
        self._stage = OwnerStage.DONE
        self._observing = False
        self._actions.clear()

    def finish_actions(self) -> list[Action]:
        """끝난 뒤 할 일: rest_pose로 둔다 (가져오기는 물건을 들고 있으니 접지 않고 carry)."""
        if self._stage is OwnerStage.DONE:
            return [Action(ActionKind.ARM_POSE, self._cfg.rest_pose)]
        return []
