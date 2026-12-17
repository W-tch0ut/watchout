"""팔 서비스 — 팔 보드와 손목 카메라를 계속 열어 두고, MQTT 명령으로 팔을 움직인다 (#123).

가져오기 단계 (팀 결정 2026-12-02)
  1 물건 찾기 · 2 물건 앞에 가기 · 4 주인한테 가기 → 최소리 (이 서비스에 pose · look · camera를 부탁)
  3 물건 잡기(grab) · 5 주인한테 물건 주기(release) → 팔
팔 보드·카메라는 한 프로그램만 열 수 있어서 이 서비스 하나가 열어 두고 모두 명령으로 쓴다.

이 파일은 "어떤 명령을 받으면 무엇을 하고 무엇을 답하나"만 판단한다. 팔을 실제로 움직이는 일은
ArmActions(scripts/30_arm_service.py가 성완님 ArmSkills로 만든 것)에 맡긴다. 그래서 진짜 팔 없이
가짜 ArmActions로 테스트할 수 있다.

명령 (arm/cmd, 명령마다 id → 답에 같은 id)
  {"cmd":"pose","name":"look"}      fold · look · carry · high → done pose_ok
                                    (막혀 목표와 POSE_FAIL_DEG보다 멀면 failed not_reached, #263)
                                     (high: 카메라를 가장 높이 들고 정면을 봄. 높이 35cm를 넘으니 서 있을 때만)
  {"cmd":"look","pan_deg":-30}      look 자세에서 좌우로 돌기 (+ 왼쪽) → done pose_ok
  {"cmd":"pan","pan_deg":60}         지금 자세 그대로 받침만 돌리기 (+ 왼쪽, 물건 찾기 #136) → done pose_ok
  {"cmd":"tilt","deg":15}           손목만 위(+)·아래(-)로 기울이기 (지금 자세 기준) → done pose_ok
  {"cmd":"twist","deg":5}            손목 비틀기만 돌리기 (화면 수평 맞추기, 지금 자세 기준) → done pose_ok
  {"cmd":"dance","moves":["wave","hello"],"bpm":150,"beats":8}   (hello = 마지막 꾸벅 인사)
                                     high 자세에서 받침·팔꿈치·손목을 멈추지 않고 흐르듯 (재롱잔치 #252)
                                     → 끝나면 처음 자세로 돌아와 done dance_ok (high가 아니면 failed)
  {"cmd":"camera","on":true}         손목 카메라 화면 보내기·멈추기 → done camera_on / camera_off
  {"cmd":"camera","on":true,"exposure":50}   노출 고정 (0.1ms 단위, 50 = 5ms. 빛 찾기, #208).
                                     "exposure":"auto"는 자동 밝기. exposure가 없으면 지금 노출 그대로
                                     (처음 켤 때는 자동). 상황판이 화면을 유지하려고 몇 초마다 보내는
                                     켜기가 빛 찾기의 어두운 노출을 되돌리지 않게. 끄면 자동으로 되돌린다
  {"cmd":"grab","target":"cup","x_cm":30,"y_cm":-2}   (물건 위치: 차 중심 기준 앞·왼쪽)
                                     → 잡는 동안 working(2초마다), done picked / failed
                                     failed 에 손목 카메라로 잰 값이 있으면 "angle"(도, 차 위에서 내려다봐
                                     반시계 +)·"offset_cm":[앞+, 왼+](가르친 집는 자리 기준)도 넣는다.
                                     못 잰 값은 키를 뺀다 (#305)
  {"cmd":"measure","target":"remote"}  재기만 (집지 않음) → done measured (angle·offset_cm)
                                     / failed (reason not_seen · sag · not_ready · not_reached).
                                     잰 뒤 팔은 재는 자세 2cm 위에 들어 두고 도착을 확인한 뒤 done.
                                     다음 measure 는 접었다 펴지 않고 바로 잰다 (#305)
  {"cmd":"release"}                  뻗고 4초 뒤 놓기 (#304)  → done released / holding
  {"cmd":"place","where":"back"}     든 물건을 바닥에 내려놓고 접기 → done placed / failed(reason)
  {"cmd":"place","where":"side","dir":"left"}   (낙상 신호 때 차가 보냄, 아래 PLACE_*)
                                     back = 방금 집은 자리(잡기 단계), side = 차 옆 바닥(dir 필수)
                                     들고 있지 않으면 움직이지 않고 바로 placed (held: false)
  {"cmd":"stop"}                     언제든 가장 먼저 멈춤     → done stopped
                                    (멈춤을 확인 못 하면 failed stop_unconfirmed, 다시 보내면 다시 멈춤)
답 (arm/status): {"id":..., "state":"working"|"done"|"ready", "result":..., "msg":..., "ts":...}
  쉬는 동안 몇 초마다 ready를 보낸다 (차가 "팔 서비스가 살아 있다"를 안다).

안전: 한 번에 한 동작만 한다. 동작 중에 온 명령은 stop · camera 말고 거절한다(busy).
stop은 동작을 기다리지 않고 바로 ArmActions.stop()을 부르고, 동작 쪽은 should_quit()으로 그만둔다.
camera 켜기·끄기는 따로 도는 카메라 일꾼이 하므로 MQTT 스레드(그래서 stop)를 막지 않는다.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

# 동작 중 working을 이 간격으로 보낸다. 차 노드는 5초 넘게 안 오면 팔이 죽은 것으로 본다 (#122).
HEARTBEAT_S = 2.0
POSES = ("fold", "look", "carry", "high", "high_wide")  # high: 손목 카메라를 가장 높이 들고 앞을 봄
# high_wide: high와 같은 높이에서 손목을 90° 더 비틀어 화면을 가로로 넓게 (누운 사람 찾기)
# 좌우 둘러보기 한계 (도). 팔 받침이 도는 범위 안에서 케이블이 꼬이지 않게 넉넉히 줄였다.
MAX_PAN_DEG = 60.0
# 손목 기울이기 한 번의 한계 (도). 관절 범위는 팔 코드(SDK)가 다시 자른다.
MAX_TILT_DEG = 45.0
# 재롱잔치 팔 춤 (#252, car/show.py). 동작마다 멈추면 로봇처럼 보여서(2026-12-11 사용자),
# 0.1초 남짓마다 다음 목표를 미리 보내 팔이 서지 않고 흐르게 한다. 값은 high 자세 기준 도.
DANCE_MOVES = ("hello", "wave", "groove")
DANCE_FRAMES_PER_BEAT = 4
MIN_DANCE_BPM, MAX_DANCE_BPM = 60, 180
MAX_DANCE_BEATS = 32  # 동작 하나의 박 수 (8의 배수: 모든 동작이 처음 자세로 돌아오는 길이)
MAX_DANCE_MOVES = 6
MAX_DANCE_TOTAL_BEATS = 64  # 동작 수 × 박 수 (가장 느린 60BPM에도 64초 → 시간 한계 안)
# 관절마다 춤에서 가는 끝(도)과 서보 속도 상한(틱/초, 약 11틱 = 1°). 받침은 팔 전체를 돌려 차가
# 흔들리지 않게 가장 낮게(그래서 크게 흔들 때는 느린 8박 주기로), 손목은 가벼워 빠르게.
# 팔꿈치는 높이가 바뀌어 조금만. 2026-12-15 실물 본 사용자: "부드러움은 그대로, 동작은 더 크게"
# → 끝을 키우고(받침 40→45·팔꿈치 6→10·손목 20→40·비틀기 25→40) 손목 속도 상한을 올림
DANCE_LIMIT_DEG = {"pan": 45.0, "elbow": 10.0, "tilt": 40.0, "twist": 40.0}
DANCE_MAX_SPEED = {"pan": 900, "elbow": 600, "tilt": 1800, "twist": 2000}
# 꾸벅 인사(hello): BOW_COUNT번, 한 번에 BOW_BEATS박, 깊이 BOW_DEG(손목 속도 상한 안에서 반 박에 닿게).
# 한 번 = 반 박 숙임 → 1/4박 멈춤 → 반 박 듦 → 1/4박 고개 든 채 쉼 (#333, 2026-12-17 사용자: 2박에
# 한 번은 느리고, 들기와 다음 숙이기가 붙어 한 번만 꾸벅이는 것처럼 보였다 → 빠르게, 사이에 쉼)
BOW_COUNT = 2
BOW_DOWN_BEATS = 0.5
BOW_HOLD_BEATS = 0.25
BOW_UP_BEATS = 0.5
BOW_REST_BEATS = 0.25
BOW_BEATS = (
    BOW_DOWN_BEATS + BOW_HOLD_BEATS + BOW_UP_BEATS + BOW_REST_BEATS
)  # 1.5박 (150BPM에 0.6초)
BOW_DEG = 30.0  # 처음 판 25°보다 조금 깊게. 35°는 반 박에 손목 속도 상한(1800)을 넘음
# 꾸벅 인사(hello)를 다른 동작처럼 처음·끝 박에서 줄이지 않는다 (모양 자체가 0에서 시작해 0으로 끝남)
DANCE_NO_FADE = ("hello",)
# 다른 동작은 처음·끝 이만큼의 박 동안 부드럽게 커지고 작아진다 (1박이면 큰 받침이 너무 빨리 0으로 돎)
DANCE_FADE_BEATS = 2
# 건네기: 이 시간 동안 아무도 안 받으면 holding (성완님 제안)
DEFAULT_RELEASE_WAIT_S = 10.0
# camera exposure: 손목 카메라 노출 고정 범위 (0.1ms 단위, 리눅스 V4L2 exposure_time_absolute).
# 빛 찾기는 50(5ms): 자동 밝기는 어두운 방에서 노출이 길어져 워치 빛이 계속 하얗게 번져
# 깜빡임이 안 찍혔다 (2026-12-10 실측: 자동 0/22 · 5ms 19/22, 사람 찾기는 그대로)
CAMERA_EXPOSURE_MIN = 1
CAMERA_EXPOSURE_MAX = 5000
CAMERA_EXPOSURE_AUTO = "auto"
# 동작마다 최대 시간 (초). 넘으면 stop과 똑같이 팔을 바로 멈추고 done failed(reason timeout)로 답한다.
# 팔이 어딘가에서 멈춰 버려도 working이 끝없이 나가 차(#122)가 영원히 잠기지 않게.
# 실물: 접기 약 3초, high 펴기 약 3.5초, 받침 120° 약 3.5초 (CLAUDE.md "팔 서비스") → 넉넉히.
DEFAULT_TIME_LIMITS_S = {
    "pose": 30.0,
    "look": 30.0,
    "pan": 30.0,
    "tilt": 20.0,
    "twist": 20.0,
    "dance": 90.0,  # 가장 긴 춤 64박을 가장 느린 60BPM으로 해도 64초 (차가 보내는 것은 약 10초)
    "grab": 90.0,  # 손목 카메라로 맞추며 잡기 + carry 자세
    # 접힘 → 재는 자세 → 재기 → 들어 두기. 2026-12-16 차 실물: 접힌 데서 약 20초, 들어 둔 데서 9~15초
    "measure": 60.0,
    # 놓을 자리 위 → 천천히 내리기 → 놓기 → 손 빼기 → 접기. 2026-12-10~11 실물 12번
    # (side 7번 14.4~16.0초, back 5자리 16.0~16.2초) 가장 느린 것 16.2초 → 여유 약 4초 두고 20초
    "place": 20.0,
}
# place: 어디에 내려놓나. back = 방금 집은 자리(물건이 있던 곳이라 비어 있음, 잡기 단계에서만),
# side = 차 옆 바닥(주인한테 가는 단계, 앞에 사람이 있을 수 있어서). 2026-12-09 팀원과 합의
PLACE_WHERE = ("back", "side")
PLACE_DIRS = ("left", "right")  # side 일 때 차 왼쪽·오른쪽 (사람이 어디 있는지 아는 차가 고름)
# 건네기는 천천히 뻗기 + 사람을 release_wait_s(10초) 기다리기 + 접기까지 하므로 그 시간에 이만큼 더 준다.
# 가상 세계(sim_arm_actions)에서 사람이 1초 만에 받아도 약 25초 → 늦게 받는 경우까지 넉넉히 60초.
RELEASE_EXTRA_S = 50.0


@dataclass(frozen=True)
class GrabResult:
    picked: bool
    reason: str = ""
    """실패 이유 (no_position, out_of_reach, not_found, empty, stopped …)."""
    retry: bool = False
    """다시 다가가서 요청하면 될 수도 있는 실패인가."""
    angle: float | None = None
    """손목 카메라로 잰 물건 돌아감 (도, 차 위에서 내려다봐 반시계 +). 못 쟀으면 None (답에서 키를 뺀다)."""
    offset_cm: tuple[float, float] | None = None
    """가르친 집는 자리보다 물건이 (앞 +, 왼 +) 몇 cm. 못 쟀으면 None (#305)."""


@dataclass(frozen=True)
class MeasureResult:
    """measure 명령의 결과 (재기만, 집지 않음). 차가 돌기·옆걸음으로 맞춰 서려고 쓴다 (#305)."""

    measured: bool
    reason: str = ""
    """못 잰 이유 (not_seen, sag: 재는 자리에 정확히 못 감, not_ready: 재는 방법이 없음)."""
    angle: float | None = None
    offset_cm: tuple[float, float] | None = None


def _reading(angle: float | None, offset_cm: tuple[float, float] | None) -> dict:
    """잰 값 → 답에 넣을 키 (잰 것만. 0° 는 잰 값이라 넣는다)."""
    out: dict = {}
    if angle is not None:
        out["angle"] = float(angle)
    if offset_cm is not None:
        out["offset_cm"] = [float(offset_cm[0]), float(offset_cm[1])]
    return out


@dataclass(frozen=True)
class PlaceResult:
    placed: bool
    reason: str = ""
    """실패 이유 (no_spot: back 인데 집은 자리를 모름, out_of_reach, blocked: 내려가다 막힘,
    release_stuck: 놓으려 했는데 집게가 안 벌어짐)."""
    held: bool = True
    """처음에 물건을 들고 있었나 (False 면 움직이지 않고 바로 placed)."""
    folded: bool = True
    """놓은 뒤 손 빼기·접기까지 끝났나. False 여도 물건은 놓았다 (차는 다시 놓으라고 하지 않는다)."""


class ArmActions(Protocol):
    """팔을 실제로 움직이는 쪽. 오래 걸리는 동작은 should_quit()이 True가 되면 그만둔다."""

    def pose(self, name: str) -> None: ...

    def look(self, pan_deg: float) -> None: ...

    def pan(self, pan_deg: float) -> None: ...

    def tilt(self, deg: float) -> None: ...

    def twist(self, deg: float) -> None: ...

    # 춤 (#252): frames를 frame_s마다 하나씩 목표로 보낸다 (도착을 기다리지 않음). high에서만
    def dance(self, frames: list[DanceFrame], frame_s: float) -> None: ...

    def grab(self, target: str, car_xy_m: tuple[float, float] | None) -> GrabResult: ...

    def release(self, wait_s: float) -> bool: ...

    def place(self, where: str, side: str | None) -> PlaceResult: ...

    # 재기만 (집지 않음). 잰 뒤 팔은 접지 않고 재는 자세 2cm 위에 들어 둔다 (차가 돌아도 안 닿게, #305)
    def measure(self, target: str) -> MeasureResult: ...

    # 팔을 바로 멈춘다. False = 동작 쪽이 정해진 시간 안에 그만두지 않아 멈췄는지 확인 못 함
    def stop(self) -> bool | None: ...

    def camera(self, on: bool, exposure: int | str | None = None) -> None:
        """exposure: 숫자 = 노출 고정, "auto" = 자동 밝기, None = 지금 노출 그대로."""
        ...


@dataclass(frozen=True)
class DanceFrame:
    """춤 한 칸의 관절 목표 (도). pan은 받침 절대 각도(왼쪽 +), 나머지는 춤 시작 자세에서 더할 값."""

    pan: float = 0.0
    elbow: float = 0.0
    tilt: float = 0.0
    twist: float = 0.0


class Stopped(Exception):
    """stop 명령으로 동작을 그만둠 (ArmActions가 던진다)."""


# pose가 막히거나 시간이 넘어 끝났을 때 목표와 이만큼(도)보다 멀면 not_reached (#263).
# 도착 판정(ArmSkills.ARRIVE_DEG 2°)보다 넓다: 무게 때문에 몇 도 처진 채 서는 것은 정상이라.
# 2026-12-14 실물: 정상 이동은 2.5° 이하(12/10 접기 10번 포함), 손으로 막은 접기는 9.5°·10.6°.
# 처음 10°는 9.5°를 통과시켜 5°로 (GPT와 상의). 짐을 든 자세의 처짐은 아직 안 잼 → 잠정값.
POSE_FAIL_DEG = 5.0
_TICKS_PER_DEG = 4096 / 360  # 서보 한 바퀴 4096칸 (#219)


class PoseNotReached(Exception):
    """pose가 목표 자세에 못 감 (막힘·시간 초과). ArmService가 failed(not_reached)로 답한다."""


def pose_shortfall(goals: dict[int, int], positions: dict[int, int | None]) -> tuple[int, float]:
    """목표와 지금 위치가 가장 많이 다른 관절과 그 차이(도). 위치를 못 읽은 관절은 무한대로 본다
    (못 읽었는데 도착했다고 하지 않게)."""
    worst_sid, worst = 0, 0.0
    for sid, goal in goals.items():
        pos = positions.get(sid)
        diff = float("inf") if pos is None else abs(pos - goal) / _TICKS_PER_DEG
        if diff > worst:
            worst_sid, worst = sid, diff
    return worst_sid, worst


class BadCommand(ValueError):
    """명령 값이 틀림. 답의 msg로 그대로 보낸다."""


Publish = Callable[[dict], None]


class ArmService:
    def __init__(
        self,
        actions: ArmActions,
        publish: Publish,
        *,
        heartbeat_s: float = HEARTBEAT_S,
        release_wait_s: float = DEFAULT_RELEASE_WAIT_S,
        time_limits_s: dict[str, float] | None = None,
        clock: Callable[[], float] = time.time,
        log: Callable[[str], None] = print,
    ) -> None:
        if heartbeat_s <= 0:
            raise ValueError("heartbeat_s must be positive")
        limits = {**DEFAULT_TIME_LIMITS_S, "release": release_wait_s + RELEASE_EXTRA_S}
        limits.update(time_limits_s or {})
        if any(v <= 0 for v in limits.values()):
            raise ValueError("time limits must be positive")
        self._actions = actions
        self._publish = publish
        self._heartbeat_s = heartbeat_s
        self._release_wait_s = release_wait_s
        self._limits = limits
        self._clock = clock
        self._log = log
        self._lock = threading.Lock()
        # working 과 done 이 뒤바뀌어 나가지 않게 '보내기'를 한 줄로 세운다 (done 뒤 working 금지, #122)
        self._send_lock = threading.Lock()
        self._busy_id: str | None = None
        self._busy_cmd = ""
        self._worker: threading.Thread | None = None
        self._timer: threading.Timer | None = None
        self._timed_out = False  # 지금 동작이 시간 초과로 이미 done을 보냈나
        self._quit = threading.Event()
        self._stop_finished = threading.Event()
        self._stop_finished.set()
        self._stop_failed = False
        # 카메라 켜기·끄기 줄 (MQTT 스레드를 막지 않게 따로 돌린다, #219)
        self._camera_jobs: queue.Queue[tuple[str | None, bool, object]] = queue.Queue()
        self._camera_thread: threading.Thread | None = None
        self._camera_idle = threading.Condition()
        self._camera_pending = 0

    def time_limit(self, cmd: str) -> float:
        """동작 하나의 최대 시간 (초)."""
        return self._limits[cmd]

    # ---------- 바깥에서 쓰는 것 ----------

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._worker is not None or not self._stop_finished.is_set()

    def should_quit(self) -> bool:
        """ArmSkills가 동작 중에 계속 묻는다. True면 그 자리에서 멈추고 Stopped를 던진다."""
        return self._quit.is_set()

    def handle(self, data: dict) -> None:
        """arm/cmd 메시지 하나를 처리한다 (MQTT 스레드에서 부른다)."""
        cmd = data.get("cmd")
        cmd_id = data.get("id") if isinstance(data.get("id"), str) else None
        if cmd == "stop":
            self._stop(cmd_id)
            return
        if cmd == "camera":
            self._camera(cmd_id, data.get("on"), data.get("exposure"))
            return
        try:
            job = self._job(cmd, data)
        except BadCommand as err:
            self._done(cmd_id, "failed", str(err), reason="bad_command")
            return
        with self._lock:
            rejection = None
            if not self._stop_finished.is_set():
                rejection = ("팔 정지 처리 중이에요", "busy")
            elif self._stop_failed:
                rejection = (
                    "팔 정지를 확인하지 못했어요. 정지 명령을 다시 보내 주세요.",
                    "stop_unconfirmed",
                )
            elif self._worker is not None:
                rejection = (f"{self._busy_cmd} 하는 중이에요", "busy")
            else:
                self._quit.clear()
                self._timed_out = False
                self._busy_id, self._busy_cmd = cmd_id, str(cmd)
                self._worker = threading.Thread(target=self._run, args=(cmd_id, job), daemon=True)
                # 시간이 넘으면 _on_timeout (이 동작이 아직 그대로일 때만 멈춤)
                self._timer = threading.Timer(
                    self._limits[str(cmd)], self._on_timeout, args=(self._worker,)
                )
                self._timer.daemon = True
                self._worker.start()
                self._timer.start()
        if rejection:
            msg, reason = rejection
            self._done(cmd_id, "failed", msg, reason=reason)

    def heartbeat(self) -> None:
        """heartbeat_s마다 부른다: 동작 중이면 working, 쉬면 ready.
        멈추라는 말(stop·시간 초과)을 받은 동작은 이미 done을 보냈으니 working을 더 보내지 않는다."""
        with self._send_lock:  # 읽기와 보내기 사이에 동작이 끝나 done이 먼저 나가는 일이 없게
            with self._lock:
                working, cmd_id, cmd = self._worker is not None, self._busy_id, self._busy_cmd
                ending = self._timed_out or self._quit.is_set()
                if not self._stop_finished.is_set() or self._stop_failed:
                    return
            if not working:
                self._send(None, "ready")
            elif not ending:
                self._send(cmd_id, "working", step=cmd)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """동작이 끝날 때까지 기다린다 (테스트·끝낼 때). 끝났으면 True."""
        with self._lock:
            worker = self._worker
        deadline = None if timeout is None else time.monotonic() + timeout
        if worker is not None:
            worker.join(timeout)
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        return self._stop_finished.wait(remaining) and not self.busy

    # ---------- 명령 → 할 일 ----------

    def _job(self, cmd: object, data: dict) -> Callable[[], tuple[str, str, dict]]:
        """명령을 '나중에 돌릴 일'로 바꾼다. 값이 틀리면 BadCommand."""
        if cmd == "pose":
            name = data.get("name")
            if name not in POSES:
                raise BadCommand(f"모르는 자세예요 ({name}). {', '.join(POSES)} 중 하나")
            return lambda: self._do_pose(name)
        if cmd in ("look", "pan"):
            pan = _number(data.get("pan_deg", 0.0))
            if pan is None or abs(pan) > MAX_PAN_DEG:
                raise BadCommand(f"pan_deg는 -{MAX_PAN_DEG:g}~{MAX_PAN_DEG:g} 사이 숫자예요")
            if cmd == "pan":
                return lambda: self._do_pan(pan)
            return lambda: self._do_look(pan)
        if cmd in ("tilt", "twist"):
            deg = _number(data.get("deg"))
            if deg is None or abs(deg) > MAX_TILT_DEG:
                raise BadCommand(f"deg는 -{MAX_TILT_DEG:g}~{MAX_TILT_DEG:g} 사이 숫자예요")
            return lambda: self._do_wrist(str(cmd), deg)
        if cmd == "dance":
            frames, frame_s = _dance_plan(data)
            return lambda: self._do_dance(frames, frame_s)
        if cmd == "grab":
            target = data.get("target")
            if not isinstance(target, str) or not target:
                raise BadCommand("grab에는 target이 있어야 해요")
            xy = _car_xy(data)
            return lambda: self._do_grab(target, xy)
        if cmd == "measure":
            target = data.get("target")
            if not isinstance(target, str) or not target:
                raise BadCommand("measure에는 target이 있어야 해요")
            return lambda: self._do_measure(target)
        if cmd == "release":
            return self._do_release
        if cmd == "place":
            where, side = data.get("where"), data.get("dir")
            if where not in PLACE_WHERE:
                raise BadCommand(f"where는 {' · '.join(PLACE_WHERE)} 중 하나예요")
            if where == "side" and side not in PLACE_DIRS:
                raise BadCommand(f"side에는 dir({' · '.join(PLACE_DIRS)})이 있어야 해요")
            return lambda: self._do_place(where, side if where == "side" else None)
        raise BadCommand(f"모르는 명령이에요 ({cmd})")

    def _do_pose(self, name: str) -> tuple[str, str, dict]:
        self._actions.pose(name)
        return "pose_ok", f"{name} 자세", {}

    def _do_look(self, pan_deg: float) -> tuple[str, str, dict]:
        self._actions.look(pan_deg)
        return "pose_ok", f"look {pan_deg:+g}°", {}

    def _do_pan(self, pan_deg: float) -> tuple[str, str, dict]:
        self._actions.pan(pan_deg)
        return "pose_ok", f"받침 {pan_deg:+g}°", {}

    def _do_wrist(self, cmd: str, deg: float) -> tuple[str, str, dict]:
        if cmd == "tilt":
            self._actions.tilt(deg)
            return "pose_ok", f"손목 {deg:+g}°", {}
        self._actions.twist(deg)
        return "pose_ok", f"손목 비틀기 {deg:+g}°", {}

    def _do_dance(self, frames: list[DanceFrame], frame_s: float) -> tuple[str, str, dict]:
        self._actions.dance(frames, frame_s)
        return "dance_ok", "팔 춤 끝", {}

    def _do_grab(self, target: str, xy: tuple[float, float] | None) -> tuple[str, str, dict]:
        result = self._actions.grab(target, xy)
        if result.picked:
            return "picked", f"{target} 집었어요", {}
        extra = {"reason": result.reason, "retry": result.retry}
        extra.update(_reading(result.angle, result.offset_cm))  # 잰 값 (차가 맞춰 서려고, #305)
        return "failed", f"{target} 못 집었어요 ({result.reason})", extra

    def _do_measure(self, target: str) -> tuple[str, str, dict]:
        result = self._actions.measure(target)
        extra = _reading(result.angle, result.offset_cm)
        if result.measured:
            return "measured", f"{target} 재었어요", extra
        return (
            "failed",
            f"{target} 못 재었어요 ({result.reason})",
            {"reason": result.reason, **extra},
        )

    def _do_release(self) -> tuple[str, str, dict]:
        if self._actions.release(self._release_wait_s):
            return "released", "건넸어요", {}
        return "holding", "아무도 안 받아서 들고 있어요", {}

    def _do_place(self, where: str, side: str | None) -> tuple[str, str, dict]:
        result = self._actions.place(where, side)
        if not result.held:
            return "placed", "들고 있는 물건이 없어요", {"held": False}
        if result.placed:
            if not result.folded:  # 놓기는 했으니 placed. 접기가 안 끝난 것만 알린다
                return (
                    "placed",
                    "내려놓았는데 팔을 다 접지 못했어요",
                    {"held": True, "folded": False},
                )
            return "placed", "바닥에 내려놓았어요", {"held": True, "folded": True}
        return "failed", f"못 내려놓았어요 ({result.reason})", {"reason": result.reason}

    # ---------- 실행 ----------

    def _run(self, cmd_id: str | None, job: Callable[[], tuple[str, str, dict]]) -> None:
        with self._send_lock:
            if not self._quit.is_set():
                self._send(cmd_id, "working", step=self._busy_cmd)
        try:
            if self._quit.is_set():
                raise Stopped()
            result, msg, extra = job()
        except Stopped:
            result, msg, extra = "stopped", "멈췄어요", {}
        except PoseNotReached as err:  # 막혀서 자세에 못 감: pose_ok로 답하지 않는다 (#263)
            self._log(f"pose not reached: {err}")
            result, msg, extra = "failed", "자세에 가지 못했어요", {"reason": "not_reached"}
        except Exception as err:  # 팔 오류가 나도 서비스는 살아 있어야 한다
            self._log(f"arm action failed: {err!r}")
            result, msg, extra = "failed", "팔 동작 중 오류가 났어요", {"reason": "error"}
        with self._send_lock:  # 보내던 working이 있으면 그게 먼저 나간 뒤에 끝을 알림
            with self._lock:
                timed_out = self._timed_out
                if self._timer is not None:
                    self._timer.cancel()
                self._worker, self._busy_id, self._busy_cmd, self._timer = None, None, "", None
            if timed_out:
                return  # 시간 초과 때 이미 done(failed, timeout)을 보냄
            if self._quit.is_set():
                result, msg, extra = "stopped", "멈췄어요", {}  # stop이 이긴다
            self._done(cmd_id, result, msg, **extra)

    def _on_timeout(self, worker: threading.Thread) -> None:
        """동작이 최대 시간을 넘김: 멈춤은 다른 스레드에 맡기고, 기다리지 않고 failed(timeout)로 답한다.
        그 뒤로 working은 안 간다. 동작·멈춤이 끝날 때까지 새 동작은 busy로 거절하고,
        멈췄는지 확인 못 하면 stop을 다시 받아 성공할 때까지 stop_unconfirmed로 거절한다."""
        with self._send_lock:
            with self._lock:
                if self._worker is not worker or self._timed_out:
                    return
                self._timed_out = True
                cmd_id, cmd = self._busy_id, self._busy_cmd
                self._quit.set()
                start_stop = self._stop_finished.is_set() and not self._stop_failed
                if start_stop:
                    self._stop_finished.clear()
            if start_stop:
                try:
                    threading.Thread(
                        target=self._finish_stop, name="arm-timeout-stop", daemon=True
                    ).start()
                except RuntimeError as err:
                    with self._lock:
                        self._stop_failed = True
                        self._stop_finished.set()
                    self._log(f"arm timeout stop could not start: {err!r}")
            limit = self._limits[cmd]
            self._log(f"TIMEOUT {cmd} ({limit:g}s) → stop")
            self._done(
                cmd_id,
                "failed",
                f"{cmd} 시간이 초과됐어요 ({limit:g}초). 팔 정지를 확인하지 못했어요.",
                reason="timeout",
                retry=False,
            )

    def _finish_stop(self) -> bool:
        """팔을 멈추고 결과를 적는다. 멈춤을 확인 못 했으면 False.
        사람이 보낸 stop도 시간 초과처럼 확인 못 하면 실패다 (#263)."""
        confirmed = None
        failed = True
        try:
            confirmed = self._actions.stop()
            failed = False
        except Exception as err:
            self._log(f"arm stop failed: {err!r}")
        finally:
            with self._lock:
                failed = failed or confirmed is False
                self._stop_failed = failed
                self._stop_finished.set()
        return not failed

    def _stop(self, cmd_id: str | None) -> None:
        with self._lock:
            self._quit.set()
            # 앞 멈춤이 끝났으면 늘 다시 멈춘다. 확인 실패 상태에서 온 stop도 팔 보드에
            # 멈춤을 다시 보내야 한다 (#263, 차는 stop_unconfirmed를 받으면 stop을 다시 보냄).
            # 멈추는 중에 겹쳐 온 stop만 바로 stop_unconfirmed로 답한다
            start_stop = self._stop_finished.is_set()
            if start_stop:
                self._stop_finished.clear()
        if not start_stop:
            with self._send_lock:
                self._done(
                    cmd_id, "failed", "팔 정지가 아직 확인되지 않았어요", reason="stop_unconfirmed"
                )
            return
        stopped = self._finish_stop()
        with self._send_lock:
            if stopped:
                self._done(cmd_id, "stopped", "멈췄어요")
            else:
                self._done(
                    cmd_id, "failed", "팔 정지를 확인하지 못했어요", reason="stop_unconfirmed"
                )

    def _camera(self, cmd_id: str | None, on: object, exposure: object = None) -> None:
        """카메라 켜기·끄기는 줄(queue)에 넣고 카메라 일꾼 스레드가 차례로 한다.
        카메라 열기·ROS 연결은 오래 걸릴 수 있어서, MQTT 스레드에서 하면 그동안 온
        stop이 기다린다 (#219)."""
        if not isinstance(on, bool):
            self._done(
                cmd_id, "failed", "camera에는 on: true/false가 있어야 해요", reason="bad_command"
            )
            return
        if (
            exposure is not None
            and exposure != CAMERA_EXPOSURE_AUTO
            and not (
                isinstance(exposure, int)
                and not isinstance(exposure, bool)
                and CAMERA_EXPOSURE_MIN <= exposure <= CAMERA_EXPOSURE_MAX
            )
        ):
            self._done(
                cmd_id,
                "failed",
                f'exposure는 {CAMERA_EXPOSURE_MIN}~{CAMERA_EXPOSURE_MAX} 정수나 "auto"여야 해요',
                reason="bad_command",
            )
            return
        with self._camera_idle:
            self._camera_pending += 1
            self._camera_jobs.put((cmd_id, on, exposure))
            if self._camera_thread is None:  # 처음 한 번만 일꾼을 만든다 (보낸 순서대로 하나씩)
                self._camera_thread = threading.Thread(
                    target=self._camera_loop, name="arm-camera", daemon=True
                )
                self._camera_thread.start()

    def wait_camera(self, timeout: float | None = None) -> bool:
        """줄에 선 카메라 켜기·끄기가 다 끝날 때까지 기다린다 (테스트·끝낼 때). 끝났으면 True."""
        with self._camera_idle:
            return self._camera_idle.wait_for(lambda: self._camera_pending == 0, timeout)

    def _camera_loop(self) -> None:
        while True:
            cmd_id, on, exposure = self._camera_jobs.get()
            try:
                self._camera_now(cmd_id, on, exposure)
            except Exception as err:  # 답 보내기 오류 하나로 일꾼이 죽으면 뒤 요청이 영영 밀린다
                self._log(f"camera job failed: {err!r}")
            finally:
                with self._camera_idle:
                    self._camera_pending -= 1
                    self._camera_idle.notify_all()

    def _camera_now(self, cmd_id: str | None, on: bool, exposure: object) -> None:
        try:
            self._actions.camera(on, exposure if on else None)
        except Exception as err:  # 카메라가 안 열려도 서비스는 산다
            self._log(f"camera failed: {err!r}")
            self._done(cmd_id, "failed", "손목 카메라를 못 열었어요", reason="camera_error")
            return
        self._done(cmd_id, "camera_on" if on else "camera_off", "손목 카메라 켬" if on else "끔")

    # ---------- 답 ----------

    def _done(self, cmd_id: str | None, result: str, msg: str, **extra: object) -> None:
        self._send(cmd_id, "done", result=result, msg=msg, **extra)

    def _send(self, cmd_id: str | None, state: str, **extra: object) -> None:
        message = {"id": cmd_id, "state": state, "ts": int(self._clock() * 1000), **extra}
        self._publish(message)


def synced_speeds(
    start: dict[int, int], goals: dict[int, int], speed: int, min_speed: int
) -> dict[int, int]:
    """관절마다 서보 속도: 가장 많이 움직이는 관절이 speed, 나머지는 움직일 양에 비례.

    팔 보드에 모든 관절을 같은 속도로 보내면 적게 움직이는 관절(어깨)이 먼저 끝난다.
    high에서 접을 때 어깨가 먼저 뒤로 눕고 팔꿈치는 펴진 채라 팔이 받침 뒤 약 19cm까지 넘어가
    차가 뒤로 넘어질 뻔했다 (2026-12-03 실물). 속도를 나누면 모두 같이 도착한다.
    min_speed 아래로는 주지 않는다 (서보는 0을 '최고 속도'로 본다). start 에 없는 관절은 speed.
    """
    if speed <= 0 or min_speed <= 0:
        raise ValueError("speeds must be positive")
    dist = {sid: abs(goal - start[sid]) for sid, goal in goals.items() if sid in start}
    far = max(dist.values(), default=0)
    out = {}
    for sid in goals:
        if sid not in dist or far == 0:
            out[sid] = speed
        else:
            out[sid] = max(min_speed, round(speed * dist[sid] / far))
    return out


def twist_goal(now: int, delta: int, center: int, limit: int) -> int:
    """손목 비틀기(관절 5) 목표 서보값. center ± limit 칸 밖으로는 보내지 않는다 (#183).

    twist는 지금 위치 기준 상대값이라 +45°를 8번 보내면 한 바퀴 돌아 손목 카메라 선이 꼬인다.
    관절 5 범위가 한 바퀴 전체(0~4095)라 Robot._clamp로는 막을 수 없어 여기서 막는다.
    이미 칸 밖에 있으면(손으로 돌림 등) 갑자기 칸 안으로 크게 돌리지 않고,
    가운데 쪽으로 가는 것만 그대로 하고 더 멀어지는 것은 제자리에 둔다.
    """
    lo, hi = center - limit, center + limit
    goal = now + delta
    if goal > hi:
        return max(hi, min(now, goal))  # 넘치면 hi, 이미 넘쳐 있었으면 더 가지 않음
    if goal < lo:
        return min(lo, max(now, goal))  # 반대쪽도 같은 규칙
    return goal


def _dance_move(name: str, beat: float) -> DanceFrame:
    """동작 name의 beat 박 자리 자세 (늦게 따라오는 관절은 dance_frames의 부드러운 시작·끝이 0으로).

    hello  꾸벅 인사: 받침은 앞(0°), 비틀기 없이 고개(손목)를 꾸벅꾸벅 두 번 (한 번에 1.5박: 반 박에
           휙 숙이고, 1/4박 멈추고, 반 박에 들고, 1/4박 쉼) 한 뒤 가만히. 좌우로 흔들면 도리도리처럼
           보여서 꾸벅으로 (2026-12-15 사용자). 1박 숙이고 2박 멈추고 2박 들기는 느려서 인사처럼 안
           보였고(2026-12-15), 2박에 한 번(1박 들기)도 느리고 한 번만 꾸벅이는 것처럼 보였다(#333)
    wave   웨이브: 받침 → 손목 끄덕 → 손목 비틀기가 4박 주기로 차례차례 늦게 따라와 물결처럼,
           팔꿈치도 4박 주기로 들썩
    groove 그루브: 받침이 8박에 걸쳐 크게 좌우로, 박마다 고개를 콕 숙이고 팔꿈치가 콩
    """
    lim = DANCE_LIMIT_DEG
    tau = 2 * math.pi
    if name == "hello":
        return DanceFrame(tilt=-BOW_DEG * _bow(beat))
    if name == "wave":
        return DanceFrame(
            pan=0.42 * lim["pan"] * math.sin(tau * beat / 4),
            tilt=0.85 * lim["tilt"] * math.sin(tau * (beat - 1) / 4),  # 받침보다 1박 늦게
            twist=lim["twist"] * math.sin(tau * (beat - 2) / 4),  # 2박 늦게
            elbow=lim["elbow"] * math.sin(tau * (beat - 3) / 4),  # 3박 늦게
        )
    if name == "groove":
        bounce = abs(math.sin(math.pi * beat))  # 박마다 0 → 1 → 0
        return DanceFrame(
            pan=0.8 * lim["pan"] * math.sin(tau * beat / 8),
            tilt=-0.5 * lim["tilt"] * bounce,
            twist=0.55 * lim["twist"] * math.sin(tau * beat / 2),
            elbow=0.7 * lim["elbow"] * bounce,
        )
    raise BadCommand(f"모르는 춤 동작이에요 ({name}). {', '.join(DANCE_MOVES)} 중 하나")


def _smooth(x: float) -> float:
    """0→1 부드러운 계단 (처음과 끝 속도가 0이라 덜컥이지 않음)."""
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _bow(beat: float) -> float:
    """꾸벅 깊이 0~1: BOW_BEATS박마다 한 번씩 BOW_COUNT번, 그 뒤 고개 든 채 가만히.

    한 번은 숙임(BOW_DOWN_BEATS) → 멈춤(BOW_HOLD_BEATS) → 듦(BOW_UP_BEATS) → 쉼(BOW_REST_BEATS).
    """
    if beat >= BOW_COUNT * BOW_BEATS:
        return 0.0
    b = beat % BOW_BEATS
    if b < BOW_DOWN_BEATS:
        return _smooth(b / BOW_DOWN_BEATS)
    b -= BOW_DOWN_BEATS
    if b < BOW_HOLD_BEATS:
        return 1.0
    b -= BOW_HOLD_BEATS
    if b < BOW_UP_BEATS:
        return 1.0 - _smooth(b / BOW_UP_BEATS)
    return 0.0


def dance_frames(moves: list[str], beats: int) -> list[DanceFrame]:
    """동작들을 이어 붙인 춤 칸 목록 (박마다 DANCE_FRAMES_PER_BEAT칸). 끝은 처음 자세(0).

    동작마다 처음 DANCE_FADE_BEATS박은 0에서 점점 커지고 마지막 박들은 0으로 점점 작아진다(덜컥이지 않게,
    동작과 동작 사이가 처음 자세로 이어진다).
    """
    frames = []
    for name in moves:
        for k in range(beats * DANCE_FRAMES_PER_BEAT):
            beat = k / DANCE_FRAMES_PER_BEAT
            edge = min(beat, beats - beat) / DANCE_FADE_BEATS
            fade = 1.0 if name in DANCE_NO_FADE else _smooth(edge)
            f = _dance_move(name, beat)
            frames.append(DanceFrame(f.pan * fade, f.elbow * fade, f.tilt * fade, f.twist * fade))
    frames.append(DanceFrame())
    return [_clamp_frame(f) for f in frames]


def _clamp_frame(f: DanceFrame) -> DanceFrame:
    lim = DANCE_LIMIT_DEG

    def cut(v: float, key: str) -> float:
        return max(-lim[key], min(lim[key], round(v, 3)))

    return DanceFrame(
        cut(f.pan, "pan"), cut(f.elbow, "elbow"), cut(f.tilt, "tilt"), cut(f.twist, "twist")
    )


def _dance_plan(data: dict) -> tuple[list[DanceFrame], float]:
    """dance 명령 값 검사 → (춤 칸 목록, 한 칸 시간)."""
    moves = data.get("moves")
    if (
        not isinstance(moves, list)
        or not 1 <= len(moves) <= MAX_DANCE_MOVES
        or any(m not in DANCE_MOVES for m in moves)
    ):
        raise BadCommand(f"moves는 {', '.join(DANCE_MOVES)} 중 1~{MAX_DANCE_MOVES}개 목록이에요")
    bpm = _number(data.get("bpm", 150))
    if bpm is None or not MIN_DANCE_BPM <= bpm <= MAX_DANCE_BPM:
        raise BadCommand(f"bpm은 {MIN_DANCE_BPM}~{MAX_DANCE_BPM} 사이 숫자예요")
    beats = data.get("beats", 8)
    bad = isinstance(beats, bool) or not isinstance(beats, int)
    if bad or beats % 8 or not 8 <= beats <= MAX_DANCE_BEATS:
        raise BadCommand(f"beats는 8~{MAX_DANCE_BEATS} 사이 8의 배수예요")
    if beats * len(moves) > MAX_DANCE_TOTAL_BEATS:
        raise BadCommand(f"춤이 너무 길어요 (동작 수 × beats ≤ {MAX_DANCE_TOTAL_BEATS})")
    return dance_frames(moves, beats), 60.0 / bpm / DANCE_FRAMES_PER_BEAT


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _car_xy(data: dict) -> tuple[float, float] | None:
    """grab의 물건 위치 (차 중심 기준, m). x_cm·y_cm 둘 다 숫자일 때만."""
    x, y = _number(data.get("x_cm")), _number(data.get("y_cm"))
    if x is None or y is None:
        return None
    return x / 100.0, y / 100.0
