"""잡기 전 맞추기: 팔이 잰 물건 방향·어긋남을 보고 차를 한 번씩 움직인다 (2026-12-16 사용자 결정).

차는 물건이 어디 있는지는 알지만 어느 방향으로 놓였는지는 모른다(사진 인식은 곧은 네모 상자만 준다).
그래서 리모컨이 비스듬하면 비스듬한 채로 서고, 성완님 팔은 가르친 방향에서 20° 넘게 돌아간 물건을
집지 않는다(2026-12-15 실물: 25° 돌아감·집는 점 10.6cm 어긋남으로 거절).

순서 (성완님과 합의: 한 번 움직이기 → 멈추기 → 다시 재기, 몰아서 계산하지 않음):
    팔 `measure` → 많이 돌아갔으면 차 돌기 한 번 → `measure` → 옆으로 어긋났으면 옆걸음 한 번
    → `measure` → 앞뒤로 어긋났으면 앞뒤 한 번 → `measure` → 다 맞으면 `grab`.

팔 답 (성완님 팔 서비스): `measure` → `{"result":"measured","angle":도,"offset_cm":[앞+, 왼+]}`.
돌아간 각도만 잰 경우(±25° 밖)는 `angle`만 온다. 각도 부호는 아직 확인하지 않아 처음엔 "물건이
+로 돌아갔으면 차도 +(왼쪽)로 돈다"로 보고, 돈 뒤 더 많이 돌아가 보이면 한 번 뒤집는다.
실제 움직임은 이 모듈이 하지 않는다(차에만 있는 가져오기 도구가 명령을 보낸다).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

# 이 안이면 돌기를 멈춘다. 팔은 20°까지 집지만 돌면 집는 점이 옮겨 가므로 여유를 둔다
DEFAULT_ANGLE_OK_DEG = 12.0
# 이 안이면 옆·앞뒤 맞추기를 멈춘다 (팔은 4cm까지 집음, 차는 더 좁게)
DEFAULT_OFFSET_OK_CM = 3.0
# 한 번에 도는 최대 각도·옮기는 최대 거리 (10cm 이하는 차가 천천히 감, car/motion.py)
DEFAULT_MAX_TURN_DEG = 30.0
DEFAULT_MAX_STEP_CM = 10.0
# 차를 움직이는 최대 횟수 (그 뒤엔 맞추기를 그만둔다)
DEFAULT_MAX_MOVES = 6
# 돈 뒤 이만큼 넘게 더 돌아가 보이면 부호가 반대라고 본다 (재기 흔들림 여유)
DEFAULT_WORSE_DEG = 3.0

MEASURED = "measured"


class AlignKind(Enum):
    TURN = "turn"  # value: 도, 왼쪽 +
    STRAFE = "strafe"  # value: cm, 왼쪽 +
    MOVE = "move"  # value: cm, 앞 +
    GRAB = "grab"  # 다 맞음 → 잡기
    GIVE_UP = "give_up"  # 그만둠 (reason)


@dataclass(frozen=True)
class GripMeasure:
    """팔이 잰 값. 못 잰 값은 None."""

    angle_deg: float | None
    fwd_cm: float | None = None
    left_cm: float | None = None

    @classmethod
    def from_reply(cls, reply: dict | None) -> GripMeasure | None:
        """팔 답 → 잰 값. 아무것도 못 쟀으면(답 없음·못 봄) None. 이상한 값은 없는 것으로 본다."""
        if not isinstance(reply, dict):
            return None
        angle = _number(reply.get("angle"))
        offset = reply.get("offset_cm")
        fwd = left = None
        if isinstance(offset, (list, tuple)) and len(offset) == 2:
            fwd, left = _number(offset[0]), _number(offset[1])
            if fwd is None or left is None:
                fwd = left = None
        if angle is None and fwd is None:
            return None
        return cls(angle, fwd, left)


@dataclass(frozen=True)
class AlignStep:
    kind: AlignKind
    value: float = 0.0
    reason: str = ""


@dataclass(frozen=True)
class GrabAlignConfig:
    angle_ok_deg: float = DEFAULT_ANGLE_OK_DEG
    offset_ok_cm: float = DEFAULT_OFFSET_OK_CM
    max_turn_deg: float = DEFAULT_MAX_TURN_DEG
    max_step_cm: float = DEFAULT_MAX_STEP_CM
    max_moves: int = DEFAULT_MAX_MOVES
    worse_deg: float = DEFAULT_WORSE_DEG

    def __post_init__(self) -> None:
        values = (
            self.angle_ok_deg,
            self.offset_ok_cm,
            self.max_turn_deg,
            self.max_step_cm,
            self.worse_deg,
        )
        if any(v <= 0 for v in values) or self.max_moves <= 0:
            raise ValueError("grab align values must be > 0")


class GrabAligner:
    """잰 값 하나를 받을 때마다 다음에 할 일 하나를 정한다."""

    def __init__(self, config: GrabAlignConfig | None = None) -> None:
        self._cfg = config or GrabAlignConfig()
        self._turn_sign = 1.0
        self._flipped = False
        self._angle_before_turn: float | None = None  # 바로 앞에 돌았으면 그때 잰 각도
        self._moves = 0

    @property
    def moves(self) -> int:
        return self._moves

    @property
    def turn_sign(self) -> float:
        return self._turn_sign

    def next_step(self, measure: GripMeasure | None) -> AlignStep:
        cfg = self._cfg
        if measure is None:
            return AlignStep(AlignKind.GIVE_UP, reason="not_seen")
        self._learn_sign(measure.angle_deg)
        if measure.angle_deg is not None and abs(measure.angle_deg) > cfg.angle_ok_deg:
            return self._move(
                AlignKind.TURN, self._turn_sign * measure.angle_deg, cfg.max_turn_deg, measure
            )
        if measure.fwd_cm is None or measure.left_cm is None:
            return AlignStep(AlignKind.GIVE_UP, reason="no_offset")  # 방향은 맞는데 집는 점을 못 잼
        if abs(measure.left_cm) > cfg.offset_ok_cm:
            return self._move(AlignKind.STRAFE, measure.left_cm, cfg.max_step_cm, measure)
        if abs(measure.fwd_cm) > cfg.offset_ok_cm:
            return self._move(AlignKind.MOVE, measure.fwd_cm, cfg.max_step_cm, measure)
        return AlignStep(AlignKind.GRAB)

    def _learn_sign(self, angle: float | None) -> None:
        before, self._angle_before_turn = self._angle_before_turn, None
        if before is None or angle is None or self._flipped:
            return
        if abs(angle) > abs(before) + self._cfg.worse_deg:
            self._turn_sign = -self._turn_sign  # 돌았더니 더 돌아가 보임 → 반대로
            self._flipped = True

    def _move(self, kind: AlignKind, value: float, limit: float, measure: GripMeasure) -> AlignStep:
        if self._moves >= self._cfg.max_moves:
            return AlignStep(AlignKind.GIVE_UP, reason="too_many_moves")
        self._moves += 1
        if kind is AlignKind.TURN:
            self._angle_before_turn = measure.angle_deg
        return AlignStep(kind, max(-limit, min(limit, value)))


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None
