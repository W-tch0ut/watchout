"""재롱잔치 (#252): 로봇카가 정해진 순서로 바퀴·팔을 움직이며 재롱을 부린다.

모터·MQTT에는 접근하지 않는다. "지금 몇 초째이니 바퀴는 이 속도, 팔에는 이 명령, 지금 소리 신호"만
정한다. 그래서 차 없이 테스트할 수 있다. 실제로 보내는 일은 car/watchout_car_node.py가 0.1초마다
update()를 불러서 한다.

재롱 종류 (명령 {"cmd":"show","name":...})
- dance: 재롱 1 (팔까지 약 23초. 2026-12-11 실물을 보며 사용자와 여러 번 바꿈).
  실룩 → 휙 돌아보기 → 도리도리 → 실룩 → 팔 높이 번쩍 → 받침 가운데 →
  팔 춤(웨이브 → 그루브 → 마지막에 정면 꾸벅 인사) →
  팔 접기로 끝. 바퀴는 음악 박자(SHOW_BPM)에 맞춘다.
  팔 춤은 팔 서비스 dance 명령 하나다: 팔 서비스가 0.1초마다 다음 목표를 미리 보내 받침·팔꿈치·
  손목이 서지 않고 흐른다 (동작 하나씩 보내면 매번 멈췄다 가서 로봇처럼 보였다, 2026-12-11 사용자).
  (2026-12-11 실물을 본 사용자 결정: 옆으로 총총 대신 제자리 도리도리, 팔은 빠른 high로 듦,
  인사는 받침 정면에서)
  빙글 한 바퀴(약 6.3초)는 길어서 재롱 1에서 빼고 재롱 2에 둔다.
- dance2: 재롱 2 (약 25초). 빙글 한 바퀴 → 실룩 → 팔 번쩍 → 받침 가운데 →
  팔 춤(그루브 → 웨이브 → 꾸벅 인사) → 팔 접기로 끝.
  두 재롱 모두 꾸벅 인사 → 팔 접기로 끝낸다
  (2026-12-15 사용자 결정, 전에는 뒤에 실룩·도리도리가 더 있었음).
  (예전 trick(묘기)은 차가 무작위로 골라 시연 때 무엇이 나올지 몰라서 정해진 재롱 2로 바꿈,
  2026-12-15 사용자 결정. 옛 앱이 trick을 보내면 demo/protocol.py가 dance2로 바꾼다)

순서표의 한 칸(ShowStep)은 "바퀴 움직임 + (있으면) 팔 명령 하나 + (있으면) 소리 신호"다.
- 칸이 시작될 때 팔 명령을 보낸다(id "show-N"). 팔이 done을 보내야 다음 칸으로 간다.
- 바퀴는 칸의 시간(duration_s) 동안 움직인다. half_s가 있으면 그 간격으로 방향을 바꿔
  왔다 갔다 한다(실룩: 가운데 → 왼쪽 → 가운데). centered면 가운데를 두고 양쪽으로
  흔든다(도리도리: 가운데 → 왼쪽 → 오른쪽 → 가운데). 팔을 기다리는 동안에도 왔다 갔다를
  이어 가고, 한 번 왕복이 끝나는 자리에서 멈춘다. 그래서 실룩은 늘 제자리로 돌아온다.
- 신호(cue)가 있는 칸이 시작되면 차가 state "show"와 칸 이름을 보낸다(폰 화면). 소리 안내는 첫
  show에 재롱 음악을 켜고 끝날 때 끈다. 효과음은 없다 (voice/announcer.py, 2026-12-11 사용자 결정).

안전
- 바퀴는 **제자리 돌기만** 한다(실룩·도리도리·빙글). 앞뒤·옆으로 가지 않으니 장애물 판단이 필요
  없다 (car/motion.py도 돌기는 장애물 판단을 하지 않는다). 흔들기는 왕복이라 처음 보던 쪽으로
  돌아온다. 테스트가 모든 순서표에서 이것을 확인한다. (vy 옆걸음 칸은 만들 수 있지만 지금은 안 씀)
- 속도는 MAX_SHOW_TURN_RAD_S·MAX_SHOW_STRAFE_MPS 아래로 둔다 (평소 돌기 1.0rad/s, 옆걸음 0.15m/s보다
  낮거나 같다).
- 팔은 high 자세(손목 카메라 약 48cm, 35cm를 넘음)로 든다. 팔 서비스 규칙대로 **팔이 high인 동안
  바퀴는 움직이지 않는다**: high부터 접기가 끝날 때까지 칸의 바퀴 속도는 0이다(테스트가 확인).
  든 채로는 팔 춤(받침·팔꿈치 조금·손목)만 하고 끝에 접는다. 접기는 받침도 정면으로 되돌린다.
  높이 드는 자세(high)는 받침을 움직이지 않으므로, 춤 전에 받침만 정면으로 천천히 돌린다(#333:
  강제 정지로 받침이 돌아간 채 시작하면 팔 춤 첫 칸에서 휙 돌았다).
- 팔이 들린 뒤 팔이 답을 안 하면(arm_lost) 팔이 높이 있을 수 있으니 바퀴를 더 움직이지 않고
  그 자리에서 재롱을 끝낸다.
- 팔 서비스가 살아 있지 않으면(arm_ready False) 팔 칸은 건너뛰고 바퀴만 한다.
  팔이 ARM_WAIT_S 넘게 답하지 않으면 그 뒤 팔 칸도 건너뛴다 (arm_lost로 알림).
- 멈춤은 차 노드가 stop()으로 바로 끝낸다. 팔이 들려 있었는지는 stop()의 반환값으로 알려 준다
  (그러면 차 노드가 팔에도 stop을 보낸다).
- 멈춘 뒤 팔을 접는다 (2026-12-11 실물: 연결 끊김으로 멈추자 팔이 48cm로 든 채 남았다, 사용자
  결정). 팔은 stop이 끝나야 새 동작을 받으므로, 팔이 다음에 done·ready를 보낼 때
  on_arm_status()가 접기 명령을 돌려준다. 접기가 실패하면 다음 소식 때 다시(최대 FOLD_TRIES번).
  🛑 강제 정지·낙상 확인은 팔을 그대로 두어야 하므로 차 노드가 cancel_fold()를 부른다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from demo.protocol import SHOW_DANCE, SHOW_DANCE2, SHOW_NAMES

# 재롱 중 바퀴 속도 상한 (car/motion.py의 평소 돌기 1.0rad/s, 옆걸음 0.15m/s보다 낮거나 같다)
MAX_SHOW_TURN_RAD_S = 1.0
MAX_SHOW_STRAFE_MPS = 0.1
# 팔 명령 하나에 칸 시간 말고 더 기다리는 최대 시간. 실물: 접기 약 3초, 받침 120° 약 3.5초
# (CLAUDE.md "팔 서비스"). 이보다 오래 답이 없으면 팔이 없는 것으로 보고 바퀴만 한다.
ARM_WAIT_S = 8.0
# 재롱 하나의 바퀴 시간 상한 (팔 기다리는 시간 뺀 것). 테스트가 순서표마다 확인한다.
MAX_SHOW_S = 25.0
# 팔 명령 id 앞에 붙는 글자. 차 노드는 이 id의 팔 답을 "가져오기 잡는 중"(#122)으로 보지 않는다.
ARM_ID_PREFIX = "show-"
# 시간 비교 여유 (초). 0.1초 칸의 소수점 오차(0.3이 0.29999…가 됨)로 방향 바꾸기·칸 끝이 한 칸씩
# 어긋나 실룩이 한쪽으로 쏠리지 않게 한다
TIME_EPS_S = 1e-6
# 멈춘 뒤 팔 접기를 보내 보는 최대 횟수 (팔이 busy 등으로 거절하면 다음 소식 때 다시)
FOLD_TRIES = 3
# 팔 서비스가 살아 있다고 보는 시간: 팔은 쉬는 동안 2초마다 ready를 보낸다 (arm/arm_service.py)
ARM_FRESH_S = 6.0

# 바퀴 움직임 (왼쪽 +). 실룩은 반 왕복마다 방향을 바꾼다.
# 박자 (#252, 2026-12-11 사용자 결정: 음악을 넣고 춤처럼). 재롱 음악(voice/make_show_clips.py
# show_music)과 같은 빠르기 150BPM이라 한 박이 0.4초이고, 바퀴 칸은 모두 박의 배수다.
# 차 노드가 0.1초마다 속도를 보내므로 박 길이는 0.1초의 배수여야 실룩이 한쪽으로 쏠리지 않는다
SHOW_BPM = 150
BEAT_S = 60 / SHOW_BPM
WIGGLE_WZ = 0.8  # 엉덩이 실룩: 한 박(0.4초)마다 좌우로 약 18°
WIGGLE_HALF_S = BEAT_S
DORI_WZ = 0.75  # 도리도리: 왼쪽 1박 → 오른쪽 2박 → 왼쪽 1박 = 가운데에서 좌우로 약 17°
DORI_HALF_S = 2 * BEAT_S
SPIN_WZ = 1.0
FULL_TURN_S = 2 * math.pi / SPIN_WZ  # 빙글 한 바퀴 (약 6.3초)
LOOK_BACK_S = 4 * BEAT_S  # 휙 돌아보기 한쪽 4박 (1.0rad/s로 약 92°)

# 팔 명령 (arm/arm_service.py 형식). high: 관절이 같이 움직이는 빠른 펴기(속도 650, 약 3.5초).
# look은 기본 속도 200이라 접힌 자세에서 6.3초 걸렸다 (2026-12-11 실물)
ARM_RAISE = {"cmd": "pose", "name": "high"}
TALL_POSES = ("high", "high_wide")  # 35cm를 넘는 자세: 이 동안 바퀴는 멈춘다
ARM_FOLD = {"cmd": "pose", "name": "fold"}
# 팔을 든 뒤 춤 전에 받침만 정면(0°)으로 (#333). 팔 춤은 받침을 절대 각도로 보내서, 강제 정지 등으로
# 받침이 돌아간 채 시작하면 첫 칸에서 받침이 춤 속도(최대 900)로 정면까지 휙 돌았다. pan은 받침 속도
# 400으로 천천히 돌고, 이미 정면이면 바로 답한다 (arm/arm_service.py pan)
ARM_CENTER = {"cmd": "pan", "pan_deg": 0}
# 팔 춤 (arm/arm_service.py dance). 동작마다 박 수 (8의 배수: 동작마다 처음 자세로 돌아옴)
ARM_DANCE_BEATS = 8


def _dance_cmd(moves: tuple[str, ...]) -> dict:
    return {"cmd": "dance", "moves": list(moves), "bpm": SHOW_BPM, "beats": ARM_DANCE_BEATS}


@dataclass(frozen=True)
class ShowStep:
    """순서표 한 칸. vy·wz는 ROS Twist와 같은 뜻 (vy 왼쪽 + m/s, wz 왼쪽 + rad/s).

    앞뒤(vx)는 없다.
    """

    label: str
    duration_s: float = 0.0
    vy: float = 0.0
    wz: float = 0.0
    half_s: float = 0.0
    """0보다 크면 이 간격으로 방향을 바꿔 왔다 갔다 한다 (실룩). 0이면 한 방향으로 계속."""
    arm: Mapping[str, object] | None = field(default=None)
    """칸이 시작될 때 팔에 보낼 명령. 팔이 done을 보내야 다음 칸으로 간다."""
    cue: bool = False
    """칸이 시작될 때 소리 신호(state "show")를 보낸다."""
    centered: bool = False
    """True면 가운데를 두고 양쪽으로 흔든다 (반 간격의 절반만 먼저 가고 방향을 바꿈, 도리도리)."""

    @property
    def period_s(self) -> float:
        """한 번 왕복하는 시간 (실룩이 아니면 0)."""
        return 2 * self.half_s


def _wiggle(label: str, cycles: int, *, cue: bool = False) -> ShowStep:
    return ShowStep(label, cycles * 2 * WIGGLE_HALF_S, wz=WIGGLE_WZ, half_s=WIGGLE_HALF_S, cue=cue)


def _dori(label: str, cycles: int, *, cue: bool = False) -> ShowStep:
    """도리도리: 제자리에서 고개 젓듯 좌우로 돈다 (가운데 → 왼쪽 → 오른쪽 → 가운데)."""
    return ShowStep(
        label, cycles * 2 * DORI_HALF_S, wz=DORI_WZ, half_s=DORI_HALF_S, cue=cue, centered=True
    )


def _spin(label: str, *, cue: bool = False) -> ShowStep:
    return ShowStep(label, FULL_TURN_S, wz=SPIN_WZ, cue=cue)


def _look_back(label: str, *, cue: bool = False) -> tuple[ShowStep, ShowStep]:
    """휙 돌아보기: 왼쪽으로 약 90° 돌고 같은 만큼 오른쪽으로 돌아온다 (두 칸, 제자리)."""
    return (
        ShowStep(label, LOOK_BACK_S, wz=SPIN_WZ, cue=cue),
        ShowStep(f"{label} 끝", LOOK_BACK_S, wz=-SPIN_WZ),
    )


def _arm(label: str, arm: Mapping[str, object], *, cue: bool = False) -> ShowStep:
    """팔 칸. 팔이 done을 보낼 때까지 바퀴는 서 있다 (팔을 높이 든 동안 차가 움직이지 않게)."""
    return ShowStep(label, arm=arm, cue=cue)


def _arm_dance(label: str, moves: tuple[str, ...], *, cue: bool = False) -> ShowStep:
    """팔 춤 칸. 칸 시간은 춤 길이라 팔이 답을 늦게 해도 그만큼 더 기다린다 (바퀴는 서 있음)."""
    beats = len(moves) * ARM_DANCE_BEATS
    return ShowStep(label, beats * BEAT_S, arm=_dance_cmd(moves), cue=cue)


# ── 순서표 ────────────────────────────────────────────
# 첫 칸에는 소리 신호를 두지 않는다: 차가 시작할 때 보내는 state "show"가 첫 소리다.

# 2026-12-11 사용자 결정: 동작을 춤처럼(멈췄다 가지 않게), 인사는 받침 정면에서
DANCE: tuple[ShowStep, ...] = (
    _wiggle("실룩실룩", 1),
    *_look_back("휙 돌아보기", cue=True),
    _dori("도리도리", 1, cue=True),
    _wiggle("실룩실룩", 1),
    _arm("팔 번쩍", ARM_RAISE, cue=True),
    _arm("받침 가운데", ARM_CENTER),  # 받침이 돌아간 채면 춤 전에 천천히 정면으로 (#333)
    # 인사(꾸벅, 받침 정면)는 춤 끝에 (2026-12-11·15 사용자 결정)
    _arm_dance("팔 춤", ("wave", "groove", "hello"), cue=True),
    _arm("팔 접기", ARM_FOLD),  # 접기가 받침·손목도 처음 자리로 되돌린다. 인사 → 접기로 끝
)
# 춤 한 세트 목표 시간 (테스트가 확인). 바퀴 6.4초 + high 약 3.7초 + 팔 춤 9.6초 + 접기 약 3.4초
# (받침 가운데는 이미 정면이면 바로 끝나서 넣지 않음. 돌아가 있었으면 60°에 약 1.7초 더)
DANCE_TARGET_S = 23.1

# 재롱 2 (2026-12-15 사용자 결정: 묘기 대신 정해진 두 번째 춤). 빙글로 시작해 분위기를 바꾸고,
# 팔 춤은 재롱 1과 순서를 바꿔 그루브부터. 끝은 똑같이 정면 꾸벅 인사
DANCE2: tuple[ShowStep, ...] = (
    _spin("빙글빙글 한 바퀴"),
    _wiggle("실룩실룩", 2, cue=True),
    _arm("팔 번쩍", ARM_RAISE, cue=True),
    _arm("받침 가운데", ARM_CENTER),  # 받침이 돌아간 채면 춤 전에 천천히 정면으로 (#333)
    _arm_dance("팔 춤", ("groove", "wave", "hello"), cue=True),
    _arm("팔 접기", ARM_FOLD),  # 인사 → 접기로 끝
)
# 재롱 2 목표 시간. 빙글 6.3초 + 실룩 1.6초 + high 약 3.7초 + 팔 춤 9.6초 + 접기 약 3.4초
DANCE2_TARGET_S = 24.6

# 이름 → (화면 이름, 순서표). 화면 이름은 demo/protocol.py SHOW_NAMES (폰과 같은 글자)
SHOWS: dict[str, tuple[str, tuple[ShowStep, ...]]] = {
    SHOW_DANCE: (SHOW_NAMES[SHOW_DANCE], DANCE),
    SHOW_DANCE2: (SHOW_NAMES[SHOW_DANCE2], DANCE2),
}


def wheel_plan(steps: tuple[ShowStep, ...]) -> tuple[float, float, float]:
    """팔을 기다리지 않을 때 순서표 전체의 (바퀴 시간, 옆으로 간 거리 m, 돈 각도 rad). 테스트용."""
    total = side = turn = 0.0
    for s in steps:
        total += s.duration_s
        if s.half_s <= 0:  # 실룩은 왕복이라 0
            side += s.vy * s.duration_s
            turn += s.wz * s.duration_s
    return total, side, turn


# ── 진행 ──────────────────────────────────────────────


@dataclass(frozen=True)
class ShowTick:
    """update() 한 번의 결과."""

    out: tuple[float, float, float] = (0.0, 0.0, 0.0)
    """바퀴 속도 (vx, vy, wz). vx는 늘 0."""
    arm_cmd: dict | None = None
    """지금 팔에 보낼 명령 (id 포함). 없으면 None."""
    cue: str | None = None
    """소리 신호를 보낼 칸의 이름. 없으면 None."""
    finished: bool = False
    """방금 재롱이 끝났다 (차 노드가 idle로 답한다)."""
    arm_lost: bool = False
    """방금 팔이 답하지 않아 이제 바퀴만 한다."""


STILL = ShowTick()


class ShowRunner:
    """재롱 하나를 진행한다. 스레드 안전하지 않다. 노드에서 lock으로 감싸서 쓴다."""

    def __init__(self) -> None:
        self._arm_seq = (
            0  # 팔 명령 id 번호 (재롱이 바뀌어도 이어서 센다: 늦게 온 옛 답과 안 섞이게)
        )
        # 멈춘 뒤 팔 접기 (재롱이 끝나도 남는다)
        self._fold_tries = 0  # 남은 보내기 횟수 (0이면 접을 일 없음)
        self._fold_id: str | None = None  # 보내고 답을 기다리는 접기 id
        self._reset()

    @property
    def active(self) -> bool:
        return bool(self._steps)

    @property
    def name(self) -> str:
        """지금 하는 순서표 이름 (dance · dance2). 안 하면 빈 글자."""
        return self._name

    @property
    def label(self) -> str:
        """화면에 보일 이름 ("재롱 1" 등). 안 하면 빈 글자."""
        return self._label

    def start(self, name: str, *, arm_ready: bool) -> str | None:
        """재롱을 시작한다. 할 순서표의 화면 이름을, 모르는 이름이면 None을 돌려준다.

        이미 하는 중이었으면 처음부터 새로 한다. 첫 칸은 다음 update()에서 시작한다.
        """
        if name not in SHOWS:
            return None
        picked = name
        label, steps = SHOWS[picked]
        self.cancel_fold()  # 새 재롱이 팔을 맡는다 (끝에 접는다)
        self._reset()
        self._name, self._label, self._steps = picked, label, steps
        self._arm_on = arm_ready
        return label

    def stop(self) -> bool:
        """그 자리에서 끝낸다. 팔이 움직이는 중이거나 들려 있었으면 True (팔에도 stop을 보내라).

        True면 팔이 멈춘 뒤 접기도 맡는다 (on_arm_status). 접지 말아야 하면 cancel_fold().
        """
        arm_busy = self.active and (self._arm_raised or self._arm_wait_id is not None)
        self._reset()
        if arm_busy:
            self._want_fold()
        return arm_busy

    @property
    def fold_pending(self) -> bool:
        """멈춘 뒤 팔을 접으려고 기다리는 중."""
        return self._fold_tries > 0 or self._fold_id is not None

    def cancel_fold(self) -> None:
        """팔을 접지 않는다 (🛑 강제 정지, 낙상 확인: 팔은 그 흐름이 다룬다)."""
        self._fold_tries = 0
        self._fold_id = None

    def on_arm_status(self, state: str, cmd_id: str | None, result: str) -> dict | None:
        """팔 소식마다 부른다. 멈춘 뒤 접을 때가 됐으면 팔에 보낼 접기 명령을 돌려준다.

        팔은 stop이 끝나면 done(stopped)을, 쉬는 동안 2초마다 ready를 보낸다. 그때 접기를 보낸다.
        """
        if self._fold_id is not None:
            if cmd_id != self._fold_id or state != "done":
                return None  # 접는 중
            self._fold_id = None
            if result == "pose_ok":
                self._fold_tries = 0  # 접었다
            # 실패(busy 등)면 바로 다시 보내지 않고 다음 소식(ready 등) 때 남은 횟수만큼 다시
            return None
        if self._fold_tries <= 0 or state not in ("done", "ready"):
            return None
        self._fold_tries -= 1
        self._arm_seq += 1
        self._fold_id = f"{ARM_ID_PREFIX}{self._arm_seq}"
        return {**ARM_FOLD, "id": self._fold_id, "source": "car"}

    def on_arm_done(self, cmd_id: str | None) -> None:
        """팔이 done을 보냈다 (결과가 실패여도 다음 칸으로 간다). 기다리던 id만 받는다."""
        if cmd_id is not None and cmd_id == self._arm_wait_id and self._started_at is not None:
            self._arm_wait_id = None
            self._arm_done_after = self._last_now - self._started_at

    def update(self, now: float) -> ShowTick:
        """0.1초마다 부른다. 칸이 끝났으면 다음 칸으로 넘어간다 (한 번에 여러 칸 넘어갈 수 있다)."""
        self._last_now = now
        if not self.active:
            return STILL
        arm_cmd: dict | None = None
        cue: str | None = None
        arm_lost = False
        for _ in range(len(self._steps) + 1):
            step = self._steps[self._index]
            if self._started_at is None:
                sent = self._begin(step, now)
                arm_cmd = sent or arm_cmd
                if step.cue:
                    cue = step.label
            elapsed = now - self._started_at
            if self._arm_wait_id is not None and now > self._arm_deadline:
                if self._arm_raised:
                    # 팔이 높이 들린 채일 수 있다: 바퀴를 더 움직이지 않고 여기서 끝낸다.
                    # 팔이 다시 소식을 보내면 접는다
                    self._reset()
                    self._want_fold()
                    return ShowTick(arm_cmd=arm_cmd, cue=cue, finished=True, arm_lost=True)
                self._arm_wait_id, self._arm_on = None, False  # 팔이 없다: 이제 바퀴만
                self._arm_done_after = elapsed
                arm_lost = True
            if elapsed < self._step_end(step) - TIME_EPS_S:
                return ShowTick(self._speed(step, elapsed), arm_cmd, cue, arm_lost=arm_lost)
            self._index += 1
            self._started_at = None
            if self._index >= len(self._steps):
                self._reset()
                return ShowTick(arm_cmd=arm_cmd, cue=cue, finished=True, arm_lost=arm_lost)
        return ShowTick(arm_cmd=arm_cmd, cue=cue, arm_lost=arm_lost)  # 닿지 않는다

    # ---------- 내부 ----------

    def _want_fold(self) -> None:
        self._fold_tries = FOLD_TRIES
        self._fold_id = None

    def _reset(self) -> None:
        self._steps: tuple[ShowStep, ...] = ()
        self._name = self._label = ""
        self._index = 0
        self._started_at: float | None = None  # 지금 칸이 시작된 시각 (아직 안 시작했으면 None)
        self._arm_on = False  # 팔 칸을 할지
        self._arm_raised = False  # 팔을 움직이게 한 적이 있고 아직 접지 않았다
        self._arm_wait_id: str | None = None  # 답을 기다리는 팔 명령 id
        self._arm_deadline = 0.0
        self._arm_done_after: float | None = None  # 지금 칸에서 팔 done이 온 때 (칸 시작부터 초)
        self._last_now = 0.0  # 마지막 update() 시각 (팔 답이 온 때를 재는 데 씀)

    def _begin(self, step: ShowStep, now: float) -> dict | None:
        """칸을 시작한다. 팔에 보낼 명령이 있으면 돌려준다."""
        self._started_at = now
        self._arm_done_after = None
        if step.arm is None or not self._arm_on:
            return None
        self._arm_seq += 1
        cmd_id = f"{ARM_ID_PREFIX}{self._arm_seq}"
        self._arm_wait_id = cmd_id
        self._arm_deadline = now + step.duration_s + ARM_WAIT_S
        # 접기가 끝나면 더는 들려 있지 않다 (접는 중 멈추면 stop()이 기다리는 id로 안다)
        self._arm_raised = step.arm.get("name") != "fold"
        return {**step.arm, "id": cmd_id, "source": "car"}

    def _step_end(self, step: ShowStep) -> float:
        """칸이 끝나는 때 (칸 시작부터 초). 팔을 기다리는 중이면 무한."""
        if step.arm is None or (self._arm_done_after is None and not self._arm_on):
            return step.duration_s  # 팔 없는 칸, 또는 팔을 건너뛰는 칸
        if self._arm_wait_id is not None:
            return math.inf
        done = self._arm_done_after or 0.0
        end = max(step.duration_s, done)
        if step.period_s > 0:  # 실룩은 왕복이 끝나는 자리에서 멈춘다 (제자리로 돌아오게)
            end = math.ceil(end / step.period_s - 1e-9) * step.period_s
        return end

    @staticmethod
    def _speed(step: ShowStep, elapsed: float) -> tuple[float, float, float]:
        sign = 1.0
        # 도리도리는 반 간격의 절반만큼 앞당겨 센다: +(h/2) → -(h) → +(h/2)
        shift = step.half_s / 2 if step.centered else 0.0
        if step.half_s > 0 and int((elapsed + shift + TIME_EPS_S) // step.half_s) % 2 == 1:
            sign = -1.0
        return (0.0, sign * step.vy, sign * step.wz)
