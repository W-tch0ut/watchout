"""가져오기 지휘자: 워치 "리모컨 가져와"(grab)부터 건네기까지 단계를 잇는다.

단계 (팀 결정 2026-12-02, 차 쪽 = 최소리 · 팔 쪽 = 성완님)
  1 찾기 (SEARCH, #136 ObjectSearch)  → 물건의 차 기준 위치
  2 물건 앞에 가기 (APPROACH_OBJECT, #117 ObjectApproach)
  3 잡기 (GRAB, 팔 서비스 grab → picked / failed)
  4 주인한테 가기 (GO_TO_OWNER)
  5 건네기 (RELEASE, 팔 서비스 release → released / holding)

이 모듈은 "지금 어느 단계를 해야 하는가"와 "실패하면 어떻게 하나"만 정한다. 각 단계를 실제로
하는 일(찾기·다가가기 반복, 팔 서비스 명령, 차 바퀴)은 실행하는 쪽(차 노드)이 하고, 끝나면
step_done(결과)로 알린다. 그래서 가짜 결과로 테스트할 수 있다.

실패 처리
- 못 찾음 / 위치를 못 셈 / 물건 앞에 못 감 → 그만두고 알린다 (팔은 접은 상태)
- 잡기 실패 + 다시 해 볼 만함(retry) → 처음(찾기)부터 한 번 더. 그래도 안 되면 그만둔다
- 잡기 실패 + 다시 해도 안 됨 → 그만둔다
- 주인을 못 찾음 → 그만두지만 물건은 들고 있는다 (떨어뜨리지 않는다)
- 건네기에서 아무도 안 받음(holding) → 한 번 더 기다린다. 그래도 안 받으면 들고 끝낸다
- 멈춤 명령 → 언제든 바로 그만둔다 (실행하는 쪽이 팔·차에 stop을 보낸다)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from demo.protocol import GRAB_TARGETS

DEFAULT_MAX_ATTEMPTS = 2  # 잡기 실패(retry) 때 처음부터 다시 하는 횟수까지 합친 시도 수
DEFAULT_MAX_RELEASE_TRIES = 2  # 아무도 안 받으면 한 번 더 기다린다


class StepKind(Enum):
    SEARCH = "search"
    APPROACH_OBJECT = "approach_object"
    GRAB = "grab"
    GO_TO_OWNER = "go_to_owner"
    RELEASE = "release"


@dataclass(frozen=True)
class Step:
    kind: StepKind
    target: str
    """팀 grab 이름 (phone·medicine·remote·glasses·cup)."""
    object_xy_m: tuple[float, float] | None = None
    """APPROACH_OBJECT: 찾은 물건의 차 기준 위치 (앞 +, 왼쪽 +)."""


@dataclass(frozen=True)
class StepResult:
    ok: bool
    reason: str = ""
    """실패 이유 (not_found, blocked, lost, empty, out_of_reach, holding …)."""
    object_xy_m: tuple[float, float] | None = None
    """SEARCH 성공 때 물건의 차 기준 위치. 셀 수 없었으면 None."""
    retry: bool = False
    """GRAB 실패 때 팔이 "다시 해 볼 만함"이라고 했는가."""


class FetchState(Enum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"


@dataclass(frozen=True)
class FetchResult:
    state: FetchState
    reason: str
    """done · not_found · cannot_locate · cannot_reach · grab_failed · owner_not_found
    · not_taken · stopped"""
    holding: bool
    """끝났을 때 팔이 물건을 들고 있는가."""
    msg: str


class FetchFlow:
    """가져오기 한 번. 스레드 안전하지 않다."""

    def __init__(
        self,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        max_release_tries: int = DEFAULT_MAX_RELEASE_TRIES,
    ) -> None:
        if max_attempts < 1 or max_release_tries < 1:
            raise ValueError("max_attempts and max_release_tries must be >= 1")
        self._max_attempts = max_attempts
        self._max_release_tries = max_release_tries
        self._target = ""
        self._step: Step | None = None
        self._state = FetchState.RUNNING
        self._result: FetchResult | None = None
        self._attempts = 0
        self._release_tries = 0
        self._holding = False

    @property
    def step(self) -> Step | None:
        """지금 할 단계. 끝났으면 None."""
        return self._step if self._state is FetchState.RUNNING else None

    @property
    def state(self) -> FetchState:
        return self._state

    @property
    def result(self) -> FetchResult | None:
        return self._result

    @property
    def holding(self) -> bool:
        return self._holding

    def start(self, target: str) -> Step:
        if target not in GRAB_TARGETS:
            raise ValueError(f"unknown grab target: {target}")
        self._target = target
        self._state = FetchState.RUNNING
        self._result = None
        self._attempts = 1
        self._release_tries = 0
        self._holding = False
        self._step = Step(StepKind.SEARCH, target)
        return self._step

    def stop(self) -> None:
        if self._state is FetchState.RUNNING:
            self._end(FetchState.STOPPED, "stopped", "멈췄어요")

    def status_msg(self) -> str:
        """폰·소리 안내에 보낼 지금 단계 설명."""
        name = self._name()
        if self._result is not None:
            return self._result.msg
        if self._step is None:
            return "대기 중"
        return {
            StepKind.SEARCH: f"{name} 찾는 중",
            StepKind.APPROACH_OBJECT: f"{name}에 다가가는 중",
            StepKind.GRAB: f"{name} 집는 중",
            StepKind.GO_TO_OWNER: f"{name} 가져가는 중",
            StepKind.RELEASE: f"{name} 건네는 중",
        }[self._step.kind]

    def step_done(self, result: StepResult) -> Step | None:
        """지금 단계가 끝났다. 다음 단계를 돌려준다 (끝났으면 None)."""
        if self._state is not FetchState.RUNNING or self._step is None:
            return None
        kind = self._step.kind
        if kind is StepKind.SEARCH:
            if not result.ok:
                return self._fail("not_found", f"{self._name()}{self._subject()} 못 찾았어요")
            if result.object_xy_m is None:
                return self._fail("cannot_locate", f"{self._name()} 위치를 못 셌어요")
            return self._go(StepKind.APPROACH_OBJECT, result.object_xy_m)
        if kind is StepKind.APPROACH_OBJECT:
            if not result.ok:
                return self._fail("cannot_reach", f"{self._name()} 앞까지 못 갔어요")
            return self._go(StepKind.GRAB)
        if kind is StepKind.GRAB:
            if result.ok:
                self._holding = True
                return self._go(StepKind.GO_TO_OWNER)
            if result.retry and self._attempts < self._max_attempts:
                self._attempts += 1
                return self._go(StepKind.SEARCH)  # 처음부터 다시 (물건이 밀렸을 수 있다)
            return self._fail("grab_failed", f"{self._name()}{self._subject()} 못 집었어요")
        if kind is StepKind.GO_TO_OWNER:
            if not result.ok:
                return self._fail("owner_not_found", "주인을 못 찾았어요. 들고 있을게요")
            return self._go(StepKind.RELEASE)
        # RELEASE
        self._release_tries += 1
        if result.ok:
            self._holding = False
            self._end(FetchState.DONE, "done", f"{self._name()} 가져왔어요")
            return None
        if self._release_tries < self._max_release_tries:
            return self._go(StepKind.RELEASE)
        return self._fail("not_taken", "아무도 안 받아서 들고 있어요")

    # ---------- 안쪽 ----------

    def _go(self, kind: StepKind, xy: tuple[float, float] | None = None) -> Step:
        self._step = Step(kind, self._target, xy)
        return self._step

    def _fail(self, reason: str, msg: str) -> None:
        self._end(FetchState.FAILED, reason, msg)
        return None

    def _end(self, state: FetchState, reason: str, msg: str) -> None:
        self._state = state
        self._result = FetchResult(state, reason, self._holding, msg)
        self._step = None

    def _name(self) -> str:
        return GRAB_TARGETS.get(self._target, self._target)

    def _subject(self) -> str:
        """을/를 (리모컨을, 휴대폰을, 안경을, 약을 / 컵을)."""
        name = self._name()
        last = name[-1:]
        if "가" <= last <= "힣":
            return "을" if (ord(last) - ord("가")) % 28 else "를"
        return "을(를)"
