"""낙상 신호 → 둘러보며 쓰러진 사람 찾기 → 다가가기 → 다시 확인 (#46).

워치 충격(이중 확인 1단계) 다음의 카메라 단계를 처음부터 끝까지 정한다.
1. 둘러보기: 팔을 high_wide(손목 카메라를 가장 높이, 가로 화면)로 들고, 차 방향(0°, 120°, 240°)마다
   받침 0° → +60° → -60°, 각각 15° 숙임(바닥) → 정면(소파 높이) 순서로 본다
   (object_search와 같은 길).
   한 곳에서 최대 5초 보며 쓰러짐 판단(FallJudge, 누움 3초)을 한다.
   사람이 1.5초 넘게 안 보이거나 2초 넘게 서 있음·앉음이면 다음 곳으로 넘어간다.
2. 다가가기: 쓰러짐을 찾으면 팔은 든 채로 받침을 가운데로 돌리고 그 방향으로 차를 돌린 뒤,
   손목 카메라로 머리 쪽을 보며 사람 앞 1m까지 천천히 다가간다 (fall_approach).
   팔을 접으면 차 카메라로는 소파에 누운 사람이 안 보이고, 막힐 때까지 가면 몸이 잘린다.
3. 다시 확인: 찾았던 숙임 각도 그대로 최대 6초 본다. 쓰러짐이 다시 확정되면
   "확정"(움직임 포함)으로 끝낸다. 사람을 봤는데 아니면 "아님", 한 장도 못 봤으면 "아님"이 아니라
   "모름"(not_seen)으로 끝낸다. 사진은 실행하는 쪽이 이때 찍는다.
끝나면 팔을 접는다(확정이면 실행하는 쪽이 접지 않고 든 채 따라 본다). 병명·원인은 판단하지 않는다.

후보 (2026-12-15 실물): 머리가 차 반대쪽으로 누우면 손목 화면에 몸이 짧은 덩어리로 보여
"모름"만 나온다. 둘러보는 동안 서 있음이 아닌 사람을 같은 자리에서 3번 넘게 보면 그 방향을
기억해 두고, 끝내 못 찾으면
결과에 넣는다(candidate_deg). 실행하는 쪽이 가까이·옆에서 다시 본다 (fall_recheck).

이 모듈은 "다음에 무엇을 할지"만 정한다 (object_search와 같은 방식).
실행하는 쪽: next_action() 실행 → action_done(), 사진마다 update(사람 한 명 또는 None).

화면 방향 → 차 방향: 손목 카메라 가로 화면은 좌우 약 66°(640px). 화면 가운데에서 왼쪽으로
떨어진 만큼 + 받침 각도가 차 기준 방향이다 (꺾인 받침 때문에 몇 도 틀릴 수 있다 → 다가가며 맞춘다).
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from car.fall_judge import FallJudge, FallJudgeConfig, FallVerdict, PoseObservation, Posture
from car.object_search import SEARCH_POSE, Action, ActionKind, SearchConfig, View, plan_moves

# 둘러보기: 15° 숙임(바닥에 쓰러진 사람)과 정면(소파 높이 사람).
# object_search의 가까운·먼 곳 자리를 쓴다.
DEFAULT_SCAN = SearchConfig(near_tilt_deg=-15.0, far_tilt_deg=0.0, min_score=0.3)
DEFAULT_OBSERVE_MAX_S = 5.0  # 누움 3초 + 여유
DEFAULT_NO_PERSON_SKIP_S = 1.5
DEFAULT_UPRIGHT_SKIP_S = 2.0
DEFAULT_CONFIRM_MAX_S = 6.0
DEFAULT_IMAGE_WIDTH_PX = 640
DEFAULT_HFOV_DEG = 66.0
# 이보다 작게 틀어져 있으면 차를 돌리지 않는다.
DEFAULT_MIN_TURN_DEG = 5.0
DEFAULT_MAX_RUN_S = 180.0
# 같은 사람 따라가기: 앞 사진의 상자와 겹치는 사람이 없으면, 가운데가 이 안에 있는 가장 가까운 사람.
# 사진 10장/초에 차가 0.3rad/s로 돌면 한 장에 약 16px 움직인다. 그보다 넉넉히.
DEFAULT_MAX_JUMP_PX = 120.0
DEFAULT_IMAGE_HEIGHT_PX = 480
# 손목 카메라 가로 화면 높이를 알려 화면 끝 조각을 누움으로 보지 않게 한다 (fall_judge)
DEFAULT_JUDGE = FallJudgeConfig(image_height_px=DEFAULT_IMAGE_HEIGHT_PX)
DEFAULT_CANDIDATE_MIN_SIGHTINGS = 3


def pick_person(
    people: Sequence[PoseObservation],
    previous_box: tuple[float, float, float, float] | None,
    max_jump_px: float = DEFAULT_MAX_JUMP_PX,
) -> PoseObservation | None:
    """여러 사람이 보일 때 쓰러짐을 판단할 한 사람을 고른다.

    점수가 가장 높은 사람을 고르면 옆에 서 있는 사람으로 바뀌어 그쪽으로 돌았다
    (2026-12-04 실물: 소파에 누운 사람에게 가다가 옆에 선 사람 쪽으로 30° 돎).
    - 앞 사진에서 고른 상자가 없으면(새로 보는 곳): 가장 누운 모양(가로/세로가 큰) 사람
    - 있으면: 그 상자와 가장 많이 겹치는 사람, 겹치는 사람이 없으면 가운데가 max_jump_px 안인
      가장 가까운 사람, 그것도 없으면 None (그 사람이 안 보임)
    """
    if not people:
        return None
    if previous_box is None:
        return max(people, key=lambda p: (p.width / max(p.height, 1.0), p.score))
    best = max(people, key=lambda p: _overlap(p.box, previous_box))
    if _overlap(best.box, previous_box) > 0.0:
        return best
    pcx, pcy = (previous_box[0] + previous_box[2]) / 2, (previous_box[1] + previous_box[3]) / 2
    nearest = min(people, key=lambda p: math.dist(p.center, (pcx, pcy)))
    return nearest if math.dist(nearest.center, (pcx, pcy)) <= max_jump_px else None


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """두 상자가 겹친 넓이 / 합친 넓이 (IoU)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class FallStage(Enum):
    SCAN = "scan"
    APPROACH = "approach"
    CONFIRM = "confirm"
    DONE = "done"
    STOPPED = "stopped"


@dataclass(frozen=True)
class FallFlowConfig:
    scan: SearchConfig = DEFAULT_SCAN
    judge: FallJudgeConfig = DEFAULT_JUDGE
    observe_max_s: float = DEFAULT_OBSERVE_MAX_S
    no_person_skip_s: float = DEFAULT_NO_PERSON_SKIP_S
    upright_skip_s: float = DEFAULT_UPRIGHT_SKIP_S
    confirm_max_s: float = DEFAULT_CONFIRM_MAX_S
    image_width_px: int = DEFAULT_IMAGE_WIDTH_PX
    hfov_deg: float = DEFAULT_HFOV_DEG
    min_turn_deg: float = DEFAULT_MIN_TURN_DEG
    max_run_s: float = DEFAULT_MAX_RUN_S
    candidate_min_sightings: int = DEFAULT_CANDIDATE_MIN_SIGHTINGS
    max_jump_px: float = DEFAULT_MAX_JUMP_PX

    def __post_init__(self) -> None:
        positives = (
            self.observe_max_s,
            self.no_person_skip_s,
            self.upright_skip_s,
            self.confirm_max_s,
            self.hfov_deg,
            self.max_run_s,
        )
        if any(v <= 0 for v in positives) or self.image_width_px <= 0:
            raise ValueError("times, field of view and image width must be positive")
        if self.observe_max_s <= self.judge.confirm_s or self.confirm_max_s <= self.judge.confirm_s:
            raise ValueError("observe windows must be longer than the fall confirm time")
        if self.candidate_min_sightings < 1 or self.max_jump_px <= 0:
            raise ValueError("candidate_min_sightings must be >= 1 and max_jump_px positive")


@dataclass(frozen=True)
class FallFlowResult:
    confirmed: bool
    reason: str
    """confirmed · not_found(둘러봐도 없음) · not_fallen(다가가 보니 아님)
    · not_seen(다가가 보니 사람이 한 장도 안 보임 = 모름) · time_limit · error"""
    moving: bool | None = None
    bearing_deg: float | None = None
    """찾았을 때 차 기준 방향 (왼쪽 +)."""
    candidate_deg: float | None = None
    """not_found일 때 서 있지 않은 사람을 이어서 본 방향 (지금 차 기준, 왼쪽 +). 없으면 None."""
    candidate_seen: int = 0


class FallFlow:
    """스레드 안전하지 않다. 실행하는 쪽이 lock으로 감싸서 쓴다."""

    def __init__(self, config: FallFlowConfig | None = None) -> None:
        self._cfg = config or FallFlowConfig()
        self._stage = FallStage.SCAN
        self._views: deque[View] = deque()
        self._view: View | None = None
        self._actions: deque[Action] = deque()
        self._observing = False
        self._observe_from = 0.0
        self._last_person = 0.0
        self._upright_since: float | None = None
        self._judge = FallJudge(self._cfg.judge)
        self._started_at = 0.0
        self._result: FallFlowResult | None = None
        self._bearing: float | None = None
        self._confirm_seen = 0
        self._candidates: dict[View, list[float]] = {}
        self._candidate_box: tuple[float, float, float, float] | None = None

    @property
    def stage(self) -> FallStage:
        return self._stage

    @property
    def result(self) -> FallFlowResult | None:
        return self._result

    @property
    def view(self) -> View | None:
        return self._view

    @property
    def observing(self) -> bool:
        return self._observing

    def start(self, now: float) -> None:
        self._views = deque(self._cfg.scan.views())
        self._started_at = now
        self._stage = FallStage.SCAN
        self._result = None
        self._candidates = {}
        first = self._views.popleft()
        self._go(None, first, [Action(ActionKind.ARM_POSE, SEARCH_POSE)])

    def stop(self) -> None:
        self._actions.clear()
        self._observing = False
        self._stage = FallStage.STOPPED

    def next_action(self) -> Action | None:
        """지금 해야 할 일. 없으면(보는 중·끝남) None. action_done() 전까지 같은 일."""
        if self._stage in (FallStage.DONE, FallStage.STOPPED) or self._observing:
            return None
        if not self._actions:
            return None
        return self._actions[0]

    def action_done(self, now: float) -> None:
        if not self._actions or self._observing or self._stage is FallStage.DONE:
            return
        self._actions.popleft()
        if self._actions:
            return
        if self._stage is FallStage.APPROACH:
            self._stage = FallStage.CONFIRM
        self._begin_observe(now)

    def update(self, person: PoseObservation | None, now: float) -> FallStage:
        """사진 한 장. 보는 중일 때만 판단한다."""
        cfg = self._cfg
        if self._stage in (FallStage.DONE, FallStage.STOPPED):
            return self._stage
        if now - self._started_at >= cfg.max_run_s:
            return self._finish(FallFlowResult(False, "time_limit"))
        if not self._observing or now < self._observe_from:
            return self._stage

        verdict = self._judge.update(person, now)
        if person is not None and person.score >= cfg.judge.min_score:
            self._last_person = now
        if verdict.fallen:
            return self._on_fallen(verdict, person, now)

        watched = now - self._observe_from
        if self._stage is FallStage.CONFIRM:
            if person is not None:
                self._confirm_seen += 1
            if watched >= cfg.confirm_max_s:
                reason = "not_fallen" if self._confirm_seen else "not_seen"
                return self._finish(FallFlowResult(False, reason, bearing_deg=self._bearing))
            return self._stage

        reading = verdict.reading
        if person is not None and reading is not None and reading.posture is not Posture.UPRIGHT:
            self._note_candidate(person)
        if reading is not None and reading.posture is Posture.UPRIGHT and verdict.lying_s == 0.0:
            self._upright_since = self._upright_since or now
        else:
            self._upright_since = None
        if (
            watched >= cfg.observe_max_s
            or now - self._last_person >= cfg.no_person_skip_s
            or (self._upright_since is not None and now - self._upright_since >= cfg.upright_skip_s)
        ):
            self._next_view()
        return self._stage

    def finish_actions(self) -> list[Action]:
        """끝난 뒤 할 일 (팔 접기)."""
        return list(self._actions) if self._stage is FallStage.DONE else []

    # ---------- 안쪽 ----------

    def bearing_of(self, person: PoseObservation, pan_deg: float) -> float:
        """화면 속 사람의 차 기준 방향 (왼쪽 +).

        받침 각도 + 화면 가운데에서 왼쪽으로 떨어진 각도.
        """
        cfg = self._cfg
        u = person.center[0]
        return pan_deg + (cfg.image_width_px / 2 - u) * cfg.hfov_deg / cfg.image_width_px

    def _on_fallen(
        self, verdict: FallVerdict, person: PoseObservation | None, now: float
    ) -> FallStage:
        if self._stage is FallStage.CONFIRM:
            return self._finish(
                FallFlowResult(True, "confirmed", moving=verdict.moving, bearing_deg=self._bearing)
            )
        assert self._view is not None
        if person is None:
            return self._stage  # 놓친 사이(1초 안)에 확정되면 다음 사진에서 방향을 잡는다
        self._bearing = self.bearing_of(person, self._view.pan_deg)
        # 팔은 든 채(손목 숙임도 그대로) 받침만 가운데로 돌리고 차를 사람 쪽으로 돌린다.
        moves = []
        if self._view.pan_deg != 0.0:
            moves.append(Action(ActionKind.ARM_PAN, 0.0))
        if abs(self._bearing) >= self._cfg.min_turn_deg:
            moves.append(Action(ActionKind.CAR_TURN, round(self._bearing, 1)))
        moves.append(Action(ActionKind.CAR_APPROACH_WATCHING))
        self._stage = FallStage.APPROACH
        self._observing = False
        self._actions = deque(moves)
        return self._stage

    def _note_candidate(self, person: PoseObservation) -> None:
        """서 있지 않은 사람 한 장. 같은 자리에서 이어서 보일 때만 센다 (튀면 처음부터)."""
        assert self._view is not None
        prev = self._candidate_box
        self._candidate_box = person.box
        sightings = self._candidates.setdefault(self._view, [])
        if prev is not None and sightings:
            pcx, pcy = (prev[0] + prev[2]) / 2, (prev[1] + prev[3]) / 2
            if math.dist(person.center, (pcx, pcy)) > self._cfg.max_jump_px:
                sightings.clear()
        heading = self._view.car_heading_deg
        sightings.append(heading + self.bearing_of(person, self._view.pan_deg))

    def _best_candidate(self) -> tuple[float, int] | None:
        """가장 많이 본 후보의 (지금 차 기준 방향, 본 횟수). 모자라면 None."""
        if not self._candidates:
            return None
        bearings = max(self._candidates.values(), key=len)
        if len(bearings) < self._cfg.candidate_min_sightings:
            return None
        heading = self._view.car_heading_deg if self._view is not None else 0.0
        relative = sum(bearings) / len(bearings) - heading
        return (relative + 180.0) % 360.0 - 180.0, len(bearings)

    def _next_view(self) -> None:
        if not self._views:
            best = self._best_candidate()
            if best is None:
                self._finish(FallFlowResult(False, "not_found"))
            else:
                self._finish(
                    FallFlowResult(
                        False, "not_found", candidate_deg=round(best[0], 1), candidate_seen=best[1]
                    )
                )
            return
        nxt = self._views.popleft()
        self._go(self._view, nxt, [])

    def _go(self, before: View | None, after: View, first: list[Action]) -> None:
        self._candidate_box = None
        self._actions = deque([*first, *plan_moves(before, after)])
        self._view = after
        self._observing = False
        if not self._actions:
            self._begin_observe(self._observe_from)

    def _begin_observe(self, now: float) -> None:
        self._observing = True
        self._observe_from = now + self._cfg.scan.settle_s
        self._last_person = self._observe_from
        self._upright_since = None
        self._confirm_seen = 0
        self._judge = FallJudge(self._cfg.judge)

    def _finish(self, result: FallFlowResult) -> FallStage:
        self._result = result
        self._stage = FallStage.DONE
        self._observing = False
        self._actions = deque([Action(ActionKind.ARM_FOLD)])
        return self._stage
