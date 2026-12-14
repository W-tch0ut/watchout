"""가져오기 1단계: 손목 카메라로 바닥 물건 찾기 (#136).

워치에서 "리모컨 가져와"(grab)를 받으면 팔 손목 카메라로 바닥을 둘러보며 물건을 찾는다.
찾으면 화면 속 위치와 그때 본 방향(차가 돈 각도, 팔 받침 각도, 가까운/먼 곳)을 돌려주고,
차 기준 위치로 바꾸는 계산(보정)과 2단계(#117 물건 앞에 가기)는 다음 단계가 맡는다.

이 모듈은 "다음에 무엇을 할지"만 정한다. 팔·차·카메라·인식 모델에는 접근하지 않는다.
실행하는 쪽(차 노드)은 next_action()이 준 일을 하고 action_done()을 부르고,
사진마다 인식 결과를 update()에 넣는다. 그래서 가짜 인식 결과로 테스트할 수 있다.

실물에서 정한 것 (2026-12-02, high_wide + 손목 숙이기)
- 30° 숙이면 바닥 약 0.3~2m. 리모컨이 1m에서 점수 0.44~0.81, 2m에서 0.32~0.62(화면 맨 위)
  → 가까운 곳(30° 숙임)과 먼 곳(15° 숙임) 두 각도로 보고, 점수 기준은 0.4
- 돌면서 보면 흔들려서 점수가 낮다 → "찾음"은 움직인 뒤 잠깐 기다렸다가(0.5초)
  1.5초 동안 보고 정한다
- 그동안 3장 넘게 잡히면 찾음 (2m에서 14장 중 11장 잡혔다)
- 멈춰서 보는 화면 사이(가장자리)에 걸친 물건은 놓쳤다 (2026-12-04 실물) → 받침·차가 도는 동안에도
  사진을 보고(낮은 기준 0.3), 후보가 보이면 그 움직임이 끝난 뒤 후보 방향으로 받침을 맞춰
  멈춰서 확인한다.
  도는 동안의 각도는 시간으로 어림한다(받침 약 34°/초, 차 약 50°/초). 아니면 하던 곳을 마저 본다
- 점수만으로는 진짜와 착각을 못 가른다 (2026-12-04 실물: 1.5m 인형 0.28~0.45, 의자 위 털 재킷 0.54)
  → collect_all이면 처음 찾은 곳에서 끝내지 않고 한 바퀴를 다 보며
  후보(0.3 이상 2장, 최고 0.4 이상)를 모은다.
  어느 후보가 진짜인지는 실행하는 쪽이 가까이 가서 다시 보고 정한다 (car/candidate_check.py)
  단, 한 곳에서 0.5 이상이 5장 넘게 잡히면 확실한 것으로 보고 바로 끝낸다(sure). 다 둘러보고
  가까이 가서 다시 보는 데 1분 넘게 걸려서 (2026-12-07 실물: 목도리 한 인형 1.1m에서 1.5초에
  0.5 이상 약 8장, 재킷 착각은 0.54 한두 장)
- 팔 받침 0° → +60° → -60°로 앞쪽 약 180°를 보고, 차를 제자리에서 120°씩 두 번 돌려 세 방향을 본다
- 팔이 35cm를 넘는 자세라 차는 제자리 회전만 한다 (앞으로 가지 않는다)

각도: 팔 받침·차 회전 모두 왼쪽 +. 손목 기울기는 위 +.
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass
from enum import Enum

DEFAULT_MIN_SCORE = 0.4
DEFAULT_CONFIRM_FRAMES = 3
DEFAULT_SETTLE_S = 0.5
DEFAULT_OBSERVE_S = 1.5
# 손목 카메라 화면이 좌우로 약 66°라 받침 ±60°면 앞쪽 약 180°. 0·±60°만 보면 두 화면 가장자리가
# 만나는 약 30° 언저리를 놓쳐(2026-12-11 빛, 2026-12-14 인형) ±30°도 본다.
DEFAULT_PANS_DEG = (0.0, 30.0, 60.0, -30.0, -60.0)
# high_wide(정면)에서 숙이는 각도. 가까운 곳 → 먼 곳 순서로 본다.
DEFAULT_NEAR_TILT_DEG = -30.0
DEFAULT_FAR_TILT_DEG = -15.0
# 앞쪽을 다 보고 나면 차를 이만큼씩 돌려 다른 방향을 본다.
# 한 방향에서 받침 ±60°로 약 186°를 봐서, 반 바퀴씩 두 방향이면 차 바로 옆(90°)이 겨우
# 맞닿아 놓쳤다 (2026-12-04 실물, 옆에 둔 빛). 120°씩 세 방향이면 이웃 방향과 약 66° 겹쳐
# 시간×속도 회전이 조금 덜 돌아도 빈 곳이 안 생긴다.
DEFAULT_CAR_TURN_DEG = 120.0
DEFAULT_CAR_TURNS = 2
DEFAULT_MAX_RUN_S = 120.0
SEARCH_POSE = "high_wide"
# 도는 동안 후보로 볼 점수. 흔들려서 낮게 나오므로 "찾음" 기준(0.4)보다 낮다.
# 후보는 멈춰서 다시 확인한다.
DEFAULT_SWEEP_MIN_SCORE = 0.3
# 받침 서보 속도 400: 120°에 약 3.5초 (2026-12-04, arm_service). 도는 중 각도 어림에 쓴다.
DEFAULT_PAN_RATE_DEG_S = 34.0
# 차 노드 회전 1.0rad/s(약 57°/초)인데 실제로는 약 87%만 돈다 (2026-12-04 /odom).
DEFAULT_TURN_RATE_DEG_S = 50.0
# 손목 카메라 가로 화면 (high_wide): 640px에 약 66°
DEFAULT_HFOV_DEG = 66.0
DEFAULT_IMAGE_WIDTH_PX = 640
# 팔 서비스가 받는 받침 각도 (±60°). 후보가 이보다 옆이면 차를 돌려서 본다.
DEFAULT_MAX_PAN_DEG = 60.0
# 후보 확인은 이만큼까지만 (착각이 많아도 둘러보기가 끝나게)
DEFAULT_MAX_CONFIRMS = 4
# 확인해서 아니었던 방향 근처(±)의 후보는 다시 확인하지 않는다
DEFAULT_REJECTED_NEAR_DEG = 10.0
# collect_all일 때 후보 기준: 멈춰서 보는 동안 이 점수 이상이 이만큼, 그중 최고가 이 점수 이상
# 옆으로 누운 인형 1.1m: 0.25~0.39가 4장 (2026-12-14 실물) → 0.25부터 세고, 3장 넘으면 0.3도 후보
DEFAULT_CANDIDATE_MIN_SCORE = 0.25
DEFAULT_CANDIDATE_MANY_FRAMES = 3
DEFAULT_CANDIDATE_MANY_SCORE = 0.3
DEFAULT_CANDIDATE_FRAMES = 2
DEFAULT_CANDIDATE_BEST_SCORE = 0.4
# 한 장뿐이어도 이 점수 이상이면 후보 (2026-12-11 실물: 1m 남짓에 옆으로 누운 인형이 곳마다
# 한 장씩(0.33, 0.51)만 잡혀 후보가 없었다. 가까이 가서 다시 보기가 진짜인지 가른다)
DEFAULT_CANDIDATE_SINGLE_SCORE = 0.5
# collect_all이어도 한 곳에서 이 점수 이상이 이만큼 잡히면 확실한 것으로 보고 바로 끝낸다
DEFAULT_SURE_MIN_SCORE = 0.5
DEFAULT_SURE_FRAMES = 5


class ActionKind(Enum):
    ARM_POSE = "arm_pose"
    """팔 자세 (value: 자세 이름)"""
    ARM_TILT = "arm_tilt"
    """손목만 기울이기, 지금 기준 (value: 도, 위 +)"""
    ARM_PAN = "arm_pan"
    """받침만 돌리기, 절대 각도 (value: 도, 왼쪽 +)"""
    CAR_TURN = "car_turn"
    """차 제자리 회전, 지금 기준 (value: 도, 왼쪽 +)"""
    ARM_FOLD = "arm_fold"
    """끝나면 팔 접기 (찾았든 못 찾았든, 달리기 전에)"""
    CAR_APPROACH = "car_approach"
    """앞으로 다가가기, 앞이 막히면 멈춤 (주인한테 가기 #136, 차 노드 approach)"""
    CAR_APPROACH_WATCHING = "car_approach_watching"
    """팔을 든 채 손목 카메라로 보며 천천히 다가가기 (낙상 흐름 #46, car.fall_approach)"""


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    value: float | str | None = None


@dataclass(frozen=True)
class View:
    """한 번 멈춰서 보는 방향."""

    car_heading_deg: float
    """처음 방향에서 차가 돈 각도 (왼쪽 +)."""
    pan_deg: float
    tilt_deg: float
    """high_wide 정면에서 손목을 숙인 각도 (위 +, 그래서 숙이면 -)."""


@dataclass(frozen=True)
class Detection:
    """인식 모델이 찾은 물건 하나 (화면 픽셀)."""

    name: str
    score: float
    box: tuple[float, float, float, float]

    @property
    def center(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


@dataclass(frozen=True)
class _Candidate:
    """도는 동안 본 후보. direction_deg는 처음 차 방향 기준 (왼쪽 +)."""

    direction_deg: float
    score: float


def wrap_deg(angle: float) -> float:
    """-180 ~ 180도로."""
    return (angle + 180.0) % 360.0 - 180.0


@dataclass(frozen=True)
class FoundObject:
    name: str
    score: float
    """잡힌 것 중 가장 높은 점수."""
    center: tuple[float, float]
    """잡힌 상자 가운데들의 가운데값 (화면 픽셀)."""
    box: tuple[float, float, float, float]
    """가장 높은 점수일 때의 상자."""
    view: View
    hits: int


class SearchState(Enum):
    IDLE = "idle"
    MOVING = "moving"
    """팔·차가 움직이는 중 (next_action을 실행하는 중)."""
    SETTLING = "settling"
    OBSERVING = "observing"
    FOUND = "found"
    NOT_FOUND = "not_found"
    TIME_LIMIT = "time_limit"
    STOPPED = "stopped"


_FINISHED = (
    SearchState.FOUND,
    SearchState.NOT_FOUND,
    SearchState.TIME_LIMIT,
    SearchState.STOPPED,
)


@dataclass(frozen=True)
class SearchConfig:
    min_score: float = DEFAULT_MIN_SCORE
    confirm_frames: int = DEFAULT_CONFIRM_FRAMES
    settle_s: float = DEFAULT_SETTLE_S
    observe_s: float = DEFAULT_OBSERVE_S
    pans_deg: tuple[float, ...] = DEFAULT_PANS_DEG
    near_tilt_deg: float = DEFAULT_NEAR_TILT_DEG
    far_tilt_deg: float = DEFAULT_FAR_TILT_DEG
    car_turn_deg: float = DEFAULT_CAR_TURN_DEG
    car_turns: int = DEFAULT_CAR_TURNS
    max_run_s: float = DEFAULT_MAX_RUN_S
    sweep_min_score: float = DEFAULT_SWEEP_MIN_SCORE
    pan_rate_deg_s: float = DEFAULT_PAN_RATE_DEG_S
    turn_rate_deg_s: float = DEFAULT_TURN_RATE_DEG_S
    hfov_deg: float = DEFAULT_HFOV_DEG
    image_width_px: int = DEFAULT_IMAGE_WIDTH_PX
    max_pan_deg: float = DEFAULT_MAX_PAN_DEG
    max_confirms: int = DEFAULT_MAX_CONFIRMS
    rejected_near_deg: float = DEFAULT_REJECTED_NEAR_DEG
    collect_all: bool = False
    """True면 다 둘러보며 후보를 모은다 (candidates).

    False면 처음 확실한 곳(min_score × confirm_frames)에서 끝."""
    candidate_min_score: float = DEFAULT_CANDIDATE_MIN_SCORE
    candidate_frames: int = DEFAULT_CANDIDATE_FRAMES
    candidate_best_score: float = DEFAULT_CANDIDATE_BEST_SCORE
    candidate_single_score: float = DEFAULT_CANDIDATE_SINGLE_SCORE
    candidate_many_frames: int = DEFAULT_CANDIDATE_MANY_FRAMES
    candidate_many_score: float = DEFAULT_CANDIDATE_MANY_SCORE
    sure_min_score: float = DEFAULT_SURE_MIN_SCORE
    sure_frames: int = DEFAULT_SURE_FRAMES
    """collect_all일 때 바로 끝내는 기준. 0이면 끝까지 다 본다."""

    def __post_init__(self) -> None:
        if not 0 <= self.min_score <= 1:
            raise ValueError("min_score must be in [0, 1]")
        if self.confirm_frames < 1 or self.car_turns < 0:
            raise ValueError("confirm_frames must be >= 1 and car_turns >= 0")
        if self.settle_s < 0 or self.observe_s <= 0 or self.max_run_s <= 0:
            raise ValueError("times must be positive")
        if not self.pans_deg:
            raise ValueError("need at least one pan angle")
        if not self.near_tilt_deg < self.far_tilt_deg <= 0:
            raise ValueError("need near_tilt_deg < far_tilt_deg <= 0 (near looks further down)")
        if not 0 <= self.candidate_min_score <= self.candidate_best_score <= 1:
            raise ValueError("need 0 <= candidate_min_score <= candidate_best_score <= 1")
        if not self.candidate_best_score <= self.candidate_single_score <= 1:
            raise ValueError("need candidate_best_score <= candidate_single_score <= 1")
        if not self.candidate_min_score <= self.candidate_many_score <= 1:
            raise ValueError("need candidate_min_score <= candidate_many_score <= 1")
        if not 0 <= self.sure_min_score <= 1 or self.sure_frames < 0:
            raise ValueError("sure_min_score must be in [0, 1] and sure_frames >= 0")
        if self.candidate_frames < 1:
            raise ValueError("candidate_frames must be >= 1")
        if not 0 <= self.sweep_min_score <= 1 or self.max_confirms < 0:
            raise ValueError("sweep_min_score must be in [0, 1] and max_confirms >= 0")
        rates = (self.pan_rate_deg_s, self.turn_rate_deg_s, self.hfov_deg, self.max_pan_deg)
        if any(v <= 0 for v in rates) or self.image_width_px <= 0 or self.rejected_near_deg < 0:
            raise ValueError("rates, field of view, image width and max pan must be positive")

    def views(self) -> list[View]:
        """보는 순서: 차 방향마다 받침 각도마다 가까운 곳 → 먼 곳."""
        out = []
        for turn in range(self.car_turns + 1):
            heading = turn * self.car_turn_deg
            for pan in self.pans_deg:
                for tilt in (self.near_tilt_deg, self.far_tilt_deg):
                    out.append(View(heading, pan, tilt))
        return out


# 물어와(가져오기): 차가 주인을 등지고 서서(던진 쪽을 봄) 찾으니 뒤쪽 반은 볼 필요가 없다.
# 차는 돌지 않고 받침 0° → +60° → -60°로 앞쪽 약 186°만, 6곳 (2026-12-07 사용자 결정).
# 낙상 흐름(car/fall_flow.py)처럼 사람이 어디 있는지 모를 때는 기본값(세 방향)을 쓴다.
FETCH_SEARCH = SearchConfig(car_turns=0, collect_all=True)


def plan_moves(before: View | None, after: View) -> list[Action]:
    """before에서 after로 가는 일들. 차를 돌릴 때는 받침을 가운데로 둔다 (팔 끝이 덜 휩쓸게)."""
    moves = []
    prev_heading = 0.0 if before is None else before.car_heading_deg
    prev_pan = 0.0 if before is None else before.pan_deg
    prev_tilt = 0.0 if before is None else before.tilt_deg
    if after.car_heading_deg != prev_heading:
        if prev_pan != 0.0:
            moves.append(Action(ActionKind.ARM_PAN, 0.0))
            prev_pan = 0.0
        moves.append(Action(ActionKind.CAR_TURN, after.car_heading_deg - prev_heading))
    if after.pan_deg != prev_pan:
        moves.append(Action(ActionKind.ARM_PAN, after.pan_deg))
    if after.tilt_deg != prev_tilt:
        moves.append(Action(ActionKind.ARM_TILT, after.tilt_deg - prev_tilt))
    return moves


class ObjectSearch:
    """물건 하나를 찾는다. 스레드 안전하지 않다. 실행하는 쪽이 lock으로 감싸서 쓴다."""

    def __init__(self, targets: frozenset[str], config: SearchConfig | None = None) -> None:
        if not targets:
            raise ValueError("need at least one target name")
        self._targets = targets
        self._cfg = config or SearchConfig()
        self._state = SearchState.IDLE
        self._views: deque[View] = deque()
        self._view: View | None = None
        self._actions: deque[Action] = deque()
        self._started_at = 0.0
        self._observe_from = 0.0
        self._hits: list[Detection] = []
        self._found: FoundObject | None = None
        # 팔·차가 지금 실제로 있는 곳 (일을 하나 끝낼 때마다 옮긴다)
        self._at = View(0.0, 0.0, 0.0)
        self._action_from: float | None = None
        self._candidate: _Candidate | None = None
        self._confirming: _Candidate | None = None
        self._rejected: list[float] = []
        self._confirms = 0
        self._candidates: list[FoundObject] = []
        self._sure = False

    @property
    def state(self) -> SearchState:
        return self._state

    @property
    def found(self) -> FoundObject | None:
        return self._found

    @property
    def view(self) -> View | None:
        return self._view

    @property
    def candidates(self) -> list[FoundObject]:
        """collect_all일 때 지금까지 모은 후보 (본 순서). found는 그중 점수가 가장 높은 것."""
        return list(self._candidates)

    @property
    def sure(self) -> bool:
        """collect_all에서 한 곳에서 확실하게 잡혀 바로 끝냈으면 True (다시 볼 필요 없음)."""
        return self._sure

    @property
    def confirming(self) -> bool:
        """도는 동안 본 후보를 멈춰서 확인하는 중이면 True."""
        return self._confirming is not None

    def start(self, now: float) -> None:
        self._views = deque(self._cfg.views())
        self._started_at = now
        self._found = None
        self._view = None
        self._at = View(0.0, 0.0, 0.0)
        self._action_from = None
        self._candidate = None
        self._confirming = None
        self._rejected = []
        self._confirms = 0
        self._candidates = []
        self._sure = False
        first = self._views.popleft()
        self._actions = deque([Action(ActionKind.ARM_POSE, SEARCH_POSE), *plan_moves(None, first)])
        self._view = first
        self._state = SearchState.MOVING

    def stop(self) -> None:
        """멈춤 명령. 남은 일은 버린다 (팔 접기는 실행하는 쪽이 판단)."""
        self._actions.clear()
        self._state = SearchState.STOPPED

    def next_action(self) -> Action | None:
        """지금 해야 할 일. 없으면(보는 중·끝남) None.

        action_done()을 부르기 전까지는 같은 일을 돌려준다.
        """
        if self._state is not SearchState.MOVING or not self._actions:
            return None
        return self._actions[0]

    def action_started(self, now: float) -> None:
        """next_action()이 준 일을 시작했다 (도는 동안 각도를 시간으로 어림하려고)."""
        if self._state is SearchState.MOVING and self._actions:
            self._action_from = now

    def update_moving(self, detections: list[Detection], now: float) -> None:
        """일을 하는 동안 본 사진. 받침·차가 도는 중이면 후보를 기억한다 (멈춰서 확인은 나중에)."""
        cfg = self._cfg
        if self._state is not SearchState.MOVING or not self._actions or self._action_from is None:
            return
        if self._confirming is not None or self._confirms >= cfg.max_confirms:
            return
        action = self._actions[0]
        if action.kind not in (ActionKind.ARM_PAN, ActionKind.CAR_TURN):
            return
        mine = [d for d in detections if d.name in self._targets and d.score >= cfg.sweep_min_score]
        if not mine:
            return
        best = max(mine, key=lambda d: d.score)
        heading, pan = self._moving_angles(action, now - self._action_from)
        offset = -(best.center[0] - cfg.image_width_px / 2) / cfg.image_width_px * cfg.hfov_deg
        direction = wrap_deg(heading + pan + offset)
        if any(abs(wrap_deg(direction - r)) < cfg.rejected_near_deg for r in self._rejected):
            return
        if self._candidate is None or best.score > self._candidate.score:
            self._candidate = _Candidate(direction, best.score)

    def action_done(self, now: float) -> None:
        """next_action()이 준 일이 끝났다. 남은 일이 없으면 잠깐 기다렸다 보기 시작한다.

        도는 동안 후보를 봤으면 하던 곳은 미루고 후보 방향을 먼저 멈춰서 본다.
        """
        if self._state is not SearchState.MOVING or not self._actions:
            return
        self._at = _apply(self._at, self._actions.popleft())
        self._action_from = None
        if self._candidate is not None:
            self._begin_confirm(now)
            return
        if not self._actions:
            self._begin_settle(now)

    def update(self, detections: list[Detection], now: float) -> SearchState:
        """사진 한 장의 인식 결과. 보는 중일 때만 센다."""
        cfg = self._cfg
        if self._state in _FINISHED:
            return self._state
        if now - self._started_at >= cfg.max_run_s:
            return self._finish(SearchState.TIME_LIMIT)
        if self._state is SearchState.SETTLING and now >= self._observe_from:
            self._state = SearchState.OBSERVING
        if self._state is not SearchState.OBSERVING:
            return self._state

        floor = cfg.candidate_min_score if cfg.collect_all else cfg.min_score
        best = self._best(detections, floor)
        if best is not None:
            self._hits.append(best)
            if not cfg.collect_all and len(self._hits) >= cfg.confirm_frames:
                self._found = self._summary()
                return self._finish(SearchState.FOUND)
            if cfg.collect_all and self._is_sure():
                self._found = self._summary()
                self._candidates.append(self._found)
                self._sure = True
                return self._finish(SearchState.FOUND)
        if now - self._observe_from >= cfg.observe_s:
            if cfg.collect_all and self._is_candidate():
                self._candidates.append(self._summary())
            if self._confirming is not None:
                self._rejected.append(self._confirming.direction_deg)
                self._confirming = None
            self._next_view(now)
        return self._state

    # ---------- 안쪽 ----------

    def _best(self, detections: list[Detection], floor: float) -> Detection | None:
        mine = [d for d in detections if d.name in self._targets and d.score >= floor]
        return max(mine, key=lambda d: d.score) if mine else None

    def _is_candidate(self) -> bool:
        cfg = self._cfg
        if not self._hits:
            return False
        top = max(d.score for d in self._hits)
        if top >= cfg.candidate_single_score:
            return True
        if len(self._hits) >= cfg.candidate_many_frames and top >= cfg.candidate_many_score:
            return True  # 약하게라도 여러 장: 가까이 가서 다시 본다
        return len(self._hits) >= cfg.candidate_frames and top >= cfg.candidate_best_score

    def _is_sure(self) -> bool:
        cfg = self._cfg
        good = sum(1 for d in self._hits if d.score >= cfg.sure_min_score)
        return cfg.sure_frames > 0 and good >= cfg.sure_frames

    def _summary(self) -> FoundObject:
        top = max(self._hits, key=lambda d: d.score)
        xs = [d.center[0] for d in self._hits]
        ys = [d.center[1] for d in self._hits]
        assert self._view is not None
        return FoundObject(
            name=top.name,
            score=top.score,
            center=(statistics.median(xs), statistics.median(ys)),
            box=top.box,
            view=self._view,
            hits=len(self._hits),
        )

    def _next_view(self, now: float) -> None:
        if not self._views:
            self._finish(SearchState.FOUND if self._pick_best() else SearchState.NOT_FOUND)
            return
        self._go_to(self._views.popleft(), now)

    def _go_to(self, view: View, now: float) -> None:
        self._actions = deque(plan_moves(self._at, view))
        self._view = view
        self._state = SearchState.MOVING
        if not self._actions:  # 이미 그곳이면 바로 본다
            self._begin_settle(now)

    def _begin_settle(self, now: float) -> None:
        self._state = SearchState.SETTLING
        self._observe_from = now + self._cfg.settle_s
        self._hits = []

    def _begin_confirm(self, now: float) -> None:
        """후보 방향을 멈춰서 본다. 하던 곳(아직 다 못 갔거나 못 본 곳)은 그다음에 마저 본다."""
        candidate, self._candidate = self._candidate, None
        assert candidate is not None and self._view is not None
        self._views.appendleft(self._view)
        self._confirming = candidate
        self._confirms += 1
        self._go_to(self._confirm_view(candidate.direction_deg), now)

    def _confirm_view(self, direction_deg: float) -> View:
        """후보가 가운데 오게 받침을 돌린 곳. 받침으로 안 닿으면 차를 그쪽으로 돌린다."""
        at = self._at
        pan = wrap_deg(direction_deg - at.car_heading_deg)
        if abs(pan) <= self._cfg.max_pan_deg:
            return View(at.car_heading_deg, pan, at.tilt_deg)
        return View(at.car_heading_deg + pan, 0.0, at.tilt_deg)

    def _moving_angles(self, action: Action, elapsed_s: float) -> tuple[float, float]:
        """도는 중 지금 (차 방향, 받침 각도) 어림. 시작 전 자리에서 시간 × 속도만큼 (목표까지)."""
        at = self._at
        if action.kind is ActionKind.ARM_PAN:
            delta = float(action.value) - at.pan_deg
            moved = min(abs(delta), self._cfg.pan_rate_deg_s * elapsed_s)
            return at.car_heading_deg, at.pan_deg + (moved if delta >= 0 else -moved)
        delta = float(action.value)
        moved = min(abs(delta), self._cfg.turn_rate_deg_s * elapsed_s)
        return at.car_heading_deg + (moved if delta >= 0 else -moved), at.pan_deg

    def _pick_best(self) -> bool:
        """모은 후보 중 점수가 가장 높은 것을 found로. 후보가 없으면 False."""
        if not self._candidates:
            return False
        self._found = max(self._candidates, key=lambda c: c.score)
        return True

    def _finish(self, state: SearchState) -> SearchState:
        if state is SearchState.TIME_LIMIT and self._pick_best():
            state = SearchState.FOUND  # 시간이 다 돼도 모은 후보는 쓴다
        self._state = state
        self._actions = (
            deque([Action(ActionKind.ARM_FOLD)]) if state is not SearchState.STOPPED else deque()
        )
        return state

    def finish_actions(self) -> list[Action]:
        """끝난 뒤 할 일 (팔 접기). 실행하는 쪽이 차례로 한다."""
        return list(self._actions) if self._state in _FINISHED else []


def _apply(at: View, action: Action) -> View:
    """일 하나를 끝낸 뒤 팔·차가 있는 곳."""
    if action.kind is ActionKind.ARM_POSE:
        return View(at.car_heading_deg, 0.0, 0.0)  # high_wide: 받침 가운데, 손목 정면
    if action.kind is ActionKind.ARM_PAN:
        return View(at.car_heading_deg, float(action.value), at.tilt_deg)
    if action.kind is ActionKind.ARM_TILT:
        return View(at.car_heading_deg, at.pan_deg, at.tilt_deg + float(action.value))
    if action.kind is ActionKind.CAR_TURN:
        return View(at.car_heading_deg + float(action.value), at.pan_deg, at.tilt_deg)
    return at
