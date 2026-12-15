"""이리 와: 팔로 워치·폰 빛을 찾아 주인 쪽으로 돈 뒤 다가가기 (#208).

예전에는 차 노드가 이리 와를 받으면 빛을 보지 않고 정면에 보이는 사람에게 갔다. 그래서 주인이 아닌
사람에게 갈 수 있었다. 빛 찾기(OwnerFind)는 시험 도구(fetch_run.py --call-first)에만 있었다.
이제 차 노드가 이리 와를 받으면 이 모듈이 아래 순서를 실행한다.

1. 팔을 high_wide로 들고 둘러보며 빛을 찾는다 (OwnerFind 순서, 집이면 앞쪽 세 곳만).
   한 곳에서 사진을 모아 성완님 find_beacon으로 깜빡임을 찾고, 그 빛이 사람 근처인지 본다
   (창문·전등 깜빡임은 사람 몸에 붙어 있지 않다, 2026-12-07 실물).
2. 빛 쪽으로 차를 돌린 뒤 다시 본다: 빛을 가진 사람이 정면인지 (여럿이면 빛에 가장 가까운 사람).
3. 팔을 든 채 손목 카메라로 빛을 확인한 그 사람만 보며 다가가고(차 노드 + car.owner_approach),
   도착하거나 멈추면 팔을 접는다(fold). 전에는 팔을 접고 차 카메라로 정면 근처 아무 사람에게
   갔는데, 앞의 물건 너머 다른 사람에게 가고 가까이서는 다리만 보여 놓쳤다 (2026-12-10 실물).
- 다 둘러봐도 빛이 없으면 아무에게도 가지 않는다: 팔을 접고 not_found (2026-12-10 사용자 결정).
- 멈춤(cancelled)이면 바로 그만둔다. 팔은 멈춘 자리에 둔다 (차 노드가 팔에도 stop을 보낸다).

"보는 눈"(look_*)은 시험 도구 fetch_run.py의 make_beacon_person_look·make_owner_verify_look을
옮긴 것이다 (2026-12-07~08 실물로 맞춘 값 그대로).

팔·바퀴·카메라·사람 찾기 칩에는 직접 닿지 않는다. 실행하는 쪽(차 노드)이 OwnerCallPorts로 넘긴다.
그래서 차 없이 가짜 함수로 시험한다. 사진은 저장하지 않는다 (메모리에서만 본다).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

import numpy as np

from car.object_search import Action, ActionKind
from car.owner_find import (
    OwnerFind,
    OwnerFindConfig,
    OwnerFindResult,
    OwnerStage,
    config_for_place,
)

# 이리 와는 물건이 없으니 끝나면 팔을 접는다 (carry는 느리고 높다)
CALL_REST_POSE = "fold"
# 집에서 둘러보는 받침 각도 (왼쪽 +). 0·±60°만 보면 두 화면 가장자리가 만나는 약 30° 언저리에서
# 빛을 못 잡았다(화면 끝은 빛 찾기가 잘 안 됨, 2026-12-11 실물).
# 30°마다 봐서 화면이 절반 넘게 겹친다
HOME_CALL_PANS_DEG = (0.0, 30.0, 60.0, -30.0, -60.0)
# 집 밖에서도 같은 각도로 본다 (2026-12-14 실물: 집 밖 0·±60°에서 빛을 놓침, 사용자 결정)
CALL_PANS_DEG = HOME_CALL_PANS_DEG
# 다 둘러봐도 주인한테 못 가면(빛 못 찾음·놓침) 처음부터 한 번 더 둘러본다 (2026-12-14 사용자 결정)
CALL_ROUNDS = 2
# high_wide 가로 화면 화각 (낙상 흐름·시험 도구와 같은 값)
WRIST_HFOV_DEG = 66.0
# 한 곳에서 빛을 보는 시간 = observe_s x 이 수 (박자가 어긋나면 1.2초로는 놓친다, 2026-12-08)
LOOKS_PER_VIEW = 3
SLIDE_STEP_S = 0.2  # 빛 창을 미는 간격
CHUNK_S = 0.4  # 사진을 이만큼씩 더 모으며 새 창을 본다 (빨리 찾으면 바로 끝)
# 사람 "근처": 상자를 양옆으로 폭만큼, 위아래로 높이의 30%씩 넓혀 본다 (팔을 벌리거나 옆에 든 손목)
BEACON_PERSON_SIDE = 1.0
BEACON_PERSON_MARGIN = 0.3
BEACON_PERSON_FRAMES = 3  # 빛이 사람 근처인지는 모은 사진 중 이만큼(고르게 뽑아)에서 본다
PERSON_MIN_FRAMES = 3  # 돈 뒤 다시 볼 때 이만큼 보여야 사람으로 본다 (한두 장 착각 거르기)
# 팔 서비스 동작 최대 시간(arm_service DEFAULT_TIME_LIMITS_S) + 여유
ARM_TIMEOUTS_S = {"pose": 35.0, "pan": 35.0, "tilt": 25.0}
# 팔이 이 안에 한마디(working·done)도 안 하면 꺼진 것으로 본다
ARM_FIRST_REPLY_S = 5.0
ARM_FAILED = "arm_failed"
# 빛 가진 사람을 확인한 뒤 다시 볼 때 빛을 놓쳤고, 그 자리에서 한 번 더 봐도 없었다
OWNER_LOST = "owner_lost"
# 사람 상자가 화면 끝에서 이만큼 안에 닿으면 잘린 것으로 본다 (픽셀)
EDGE_PX = 4.0
"""결과 reason: 팔이 답하지 않거나 실패해서 더 못 봄 (OwnerFind의 cannot_reach 대신)."""

Box = tuple[float, float, float, float]
"""사람 상자 (x0, y0, x1, y1), 원래 사진 픽셀."""


class BeaconFound(Protocol):
    """성완님 find_beacon 결과 중 쓰는 것 (arm/vision/beacon.py BeaconResult)."""

    found: bool
    angle_deg: float
    x_px: float
    y_px: float
    hz: float
    contrast: float
    size_px: float
    separation: float
    reason: str


@dataclass(frozen=True)
class Look:
    """한 곳에서 본 결과."""

    found: bool
    angle_deg: float = 0.0
    """화면 가운데 기준 각도 (왼쪽 +)."""
    info: str = ""
    on_person: bool = False
    """빛을 가진 사람을 봤다 (다시 보기에서 주인 확인)."""


@dataclass
class OwnerCallPorts:
    """실행하는 쪽이 넘기는 손발. 모두 이리 와를 돌리는 스레드에서 부른다 (오래 걸려도 됨)."""

    arm: Callable[[dict, float], bool]
    """팔 명령 하나 (cmd, 최대 시간). 끝나고 성공이면 True."""
    turn: Callable[[float], bool]
    """차 제자리 회전 (도, 왼쪽 +). 다 돌았으면 True."""
    approach: Callable[[], bool]
    """팔을 든 채 손목 카메라로 정면 사람(빛을 확인한 사람)에게 다가가기. 도착하면 True."""
    collect: Callable[[float, float], tuple[list[np.ndarray], list[float]]]
    """(시작 시각, 초) → 그동안 온 손목 컬러 사진들과 시각. 시작 시각까지 기다렸다 모은다."""
    people: Callable[[np.ndarray], list[Box]]
    """사진 한 장 속 사람 상자들."""
    find: Callable[[Sequence[np.ndarray], Sequence[float]], BeaconFound]
    """깜빡이는 빛 찾기 (find_beacon에 화각·설정을 채운 것)."""
    now: Callable[[], float]
    sleep: Callable[[float], None]
    cancelled: Callable[[], bool]
    """멈춤이 들어왔나. True면 바로 그만둔다."""
    log: Callable[[str], None] = lambda _msg: None


def call_config(docked: bool) -> OwnerFindConfig:
    """이리 와 둘러보기: 집이면 앞쪽만 30°마다 5곳(#208), 빛을 못 찾으면 아무에게도 안 감,
    팔은 든 채 다가감."""
    base = OwnerFindConfig(rest_pose=CALL_REST_POSE, approach_arm_up=True, fallback_to_person=False)
    cfg = config_for_place(docked, base)
    return replace(cfg, pans_deg=CALL_PANS_DEG)  # 집 밖도 30°마다 (차 방향마다 5곳)


# ---------- 주인 앞 기억 (2026-12-14 사용자 결정) ----------
# 이리 와로 주인 앞에 선 자리에서 안 움직였으면 물어와는 이리 와를 건너뛰고 바로 등지고 돈다.
# 화면으로 "주인 앞인가"를 보면 2m 사람도 크게 보여 틀렸다(2026-12-11) → 차가 움직였는지만 본다.
# 물어와로 그 자리에 돌아오면(오차 약 6cm) 돌아온 자리를 새 주인 앞으로 기억한다(오차가 쌓이지 않게)
AT_OWNER_MOVE_M = 0.10
AT_OWNER_TURN_DEG = 20.0
AT_OWNER_MAX_S = 600.0  # 오래되면 주인이 자리를 옮겼을 수 있다


@dataclass(frozen=True)
class OwnerSpot:
    """주인 앞이라고 기억한 차 자리 (차 노드 위치 기준)와 기억한 때 (monotonic 초)."""

    x: float
    y: float
    theta: float
    """방향 (rad)."""
    at: float


def still_at_owner(spot: OwnerSpot | None, x: float, y: float, theta: float, now: float) -> bool:
    """기억한 주인 앞 자리에서 거의 안 움직였고 오래되지 않았나. 기억이 없으면 False."""
    if spot is None or now - spot.at > AT_OWNER_MAX_S:
        return False
    turned = abs((math.degrees(theta - spot.theta) + 180.0) % 360.0 - 180.0)
    return math.hypot(x - spot.x, y - spot.y) <= AT_OWNER_MOVE_M and turned <= AT_OWNER_TURN_DEG


def look_again(result: OwnerFindResult | None, round_no: int) -> bool:
    """round_no(1부터)번째 둘러보기가 끝난 뒤 한 번 더 둘러볼지. 멈춤(None)이면 안 함."""
    if result is None or round_no >= CALL_ROUNDS:
        return False
    return result.reason in ("not_found", OWNER_LOST)


# ---------- 사람과 빛 (순수 계산) ----------


def pick_owner(boxes: Sequence[Box], ref_x: float) -> Box | None:
    """사람 상자 중 가로 위치 ref_x(빛 또는 화면 가운데)에 가장 가까운 사람. 없으면 None.

    상자 안에 ref_x가 들어 있으면 거리 0이고, 그런 사람이 여럿이면 상자 가운데가 더 가까운 쪽.
    """
    if not boxes:
        return None
    return min(
        boxes,
        key=lambda b: (max(b[0] - ref_x, 0.0, ref_x - b[2]), abs((b[0] + b[2]) / 2 - ref_x)),
    )


def near_beacon(box: Box, beacon_x: float) -> bool:
    """빛이 사람 "근처"인가: 상자를 양옆으로 폭만큼 넓혀 본다 (가로만)."""
    x0, _, x1, _ = box
    side = (x1 - x0) * BEACON_PERSON_SIDE
    return x0 - side <= beacon_x <= x1 + side


def beacon_in_box(box: Box, x_px: float, y_px: float) -> bool:
    """빛 점이 넓힌 사람 상자 안인가 (양옆 폭만큼, 위아래 높이의 30%)."""
    x0, y0, x1, y1 = box
    mx, my = (x1 - x0) * BEACON_PERSON_SIDE, (y1 - y0) * BEACON_PERSON_MARGIN
    return x0 - mx <= x_px <= x1 + mx and y0 - my <= y_px <= y1 + my


def beacon_on_person(
    people: Callable[[np.ndarray], list[Box]],
    frames: Sequence[np.ndarray],
    x_px: float,
    y_px: float,
) -> tuple[Box | None, int]:
    """깜빡이는 점이 사람 근처에 있나. (그 사람 상자 또는 None, 본 사람 수).

    몇 장만 고르게 뽑아 본다.
    """
    if not frames:
        return None, 0
    picks = np.linspace(0, len(frames) - 1, BEACON_PERSON_FRAMES).round().astype(int)
    seen = 0
    for i in sorted(set(picks.tolist())):
        for box in people(frames[i]):
            seen += 1
            if beacon_in_box(box, x_px, y_px):
                return box, seen
    return None, seen


def beacon_detail(res: BeaconFound) -> str:
    """기록용 깜빡임 숫자 (화면 위치·크기·밝기 차이·또렷함).

    착각이 어디서 왔는지 되짚으려고 남긴다. 사진은 남기지 않는다.
    """
    return (
        f"{res.hz:.1f}Hz @({res.x_px:.0f},{res.y_px:.0f}) 크기 {res.size_px:.1f}px "
        f"대비 {res.contrast:.0f} 또렷 {res.separation:.1f}"
    )


def box_detail(box: Box) -> str:
    return f"사람 ({box[0]:.0f},{box[1]:.0f})-({box[2]:.0f},{box[3]:.0f})"


def pixel_angle(x_px: float, width: int, hfov_deg: float = WRIST_HFOV_DEG) -> float:
    """화면 가로 위치 → 각도 (왼쪽 +). beacon.pixel_to_angle과 같은 계산 (보정값 없을 때)."""
    fx = (width / 2) / np.tan(np.radians(hfov_deg) / 2)
    return float(np.degrees(np.arctan((width / 2 - x_px) / fx)))


# ---------- 보는 눈 ----------


def look_beacon_sliding(
    ports: OwnerCallPorts, start: float, window_s: float, total_s: float
) -> tuple[BeaconFound | None, list[np.ndarray], int]:
    """total_s까지 사진을 모으며 window_s 창을 SLIDE_STEP_S씩 밀어 빛을 찾는다.

    (결과, 그 창 사진, 모은 사진 수). 카메라(약 9장/초)와 워치 깜빡임(2Hz)의 박자가
    어긋나는 구간에서는 판정이 떨어진다. 같은 사진에서 창을 밀면 박자가 맞는 구간을 고른다
    (2026-12-08 정면 2.5m: 첫 1.2초 5/12 → 밀어보기 11/12, 엉뚱한 깜빡임이 더 잡히지 않음).
    """
    frames, times = ports.collect(start, window_s)
    next_from = times[0] if times else start
    last: BeaconFound | None = None
    while not ports.cancelled():
        while times and next_from + window_s <= times[-1] + 1e-6:
            idx = [i for i, t in enumerate(times) if next_from <= t < next_from + window_s]
            res = ports.find([frames[i] for i in idx], [times[i] for i in idx])
            last = res
            if res.found:
                return res, [frames[i] for i in idx], len(frames)
            next_from += SLIDE_STEP_S
        if not times or times[-1] - times[0] >= total_s - 1e-6:
            break
        more, more_t = ports.collect(ports.now(), CHUNK_S)
        if not more:
            break
        # 새로 모을 때 직전 마지막 사진이 한 번 더 들어올 수 있다 (같은 시각은 버림)
        fresh = [i for i, t in enumerate(more_t) if t > times[-1]]
        frames += [more[i] for i in fresh]
        times += [more_t[i] for i in fresh]
    return last, frames, len(frames)


def look_scan(ports: OwnerCallPorts, start: float, seconds: float) -> Look:
    """둘러보는 눈: 워치 빛 + 그 빛이 사람 근처인지."""
    total = seconds * LOOKS_PER_VIEW
    count = 0
    off_person: tuple[BeaconFound, int] | None = None
    while total > 0 and not ports.cancelled():
        t0 = ports.now()
        res, frames, n = look_beacon_sliding(ports, start, seconds, total)
        count += n
        if res is None or not res.found:
            break
        box, seen = beacon_on_person(ports.people, frames, res.x_px, res.y_px)
        if box is not None:
            why = f"사람 근처 빛 {beacon_detail(res)}, {box_detail(box)}, {count}장"
            return Look(True, res.angle_deg, why)
        off_person = off_person or (res, seen)
        total -= ports.now() - max(t0, start)
        start = ports.now()
    if off_person is not None:
        # 앉은 사람은 팔 카메라에 사람으로 잘 안 잡혀 진짜 빛도 버려졌다 (2026-12-08).
        # 돈 뒤 다시 보기가 빛을 한 번 더 확인하고, 없으면 착각으로 보고 남은 곳을 둘러본다
        res, seen = off_person
        why = f"빛 {beacon_detail(res)} (사람 근처 아님, 사람 {seen}명) → 돌아서 확인"
        return Look(True, res.angle_deg, why)
    return Look(False, 0.0, f"빛 없음 ({count}장)")


def look_verify(ports: OwnerCallPorts, start: float, seconds: float) -> Look:
    """돈 뒤 다시 보는 눈: 빛을 다시 찾아 빛에 가장 가까운 사람 쪽 각도.

    사람이 여럿이면 가장 큰(가까운) 사람이 아니라 빛을 가진 사람을 고른다 (2026-12-07 실물: 가장 큰
    사람을 골라 다른 사람에게 감). 빛을 끝내 못 보면 found=False다. 처음 다시 볼 때면 OwnerFind가
    착각으로 보고 남은 곳을 둘러보고, 그 뒤면 빛이 꺼진 것으로 보고 지금 방향을 믿는다. 전에는 화면
    가운데 사람으로 봤는데, 빛을 끈 시험에서 1.7Hz 다른 깜빡임을 한 번 보고 정면 사람에게 갔다
    (2026-12-10 실물. 3.6초를 밀며 보면 진짜 빛은 다시 볼 때 매번 잡혔다).

    근처에 사람이 없는 빛을 잡으면 남은 시간 동안 사람 근처 빛을 더 찾고, 끝까지 없으면 안 보인
    것으로 친다. 다가가기는 빛 가진 사람만 따라가니 사람 없는 빛 방향을 믿어도 갈 수 없다.
    2026-12-11 실물: 빛 가진 사람을 확인한 뒤 화면 왼쪽 위 사람 없는 깜빡임으로 26° 더 돌아 주인을
    놓쳤고, 집에서 왼쪽 사람 없는 깜빡임을 다시 볼 때도 믿어 그쪽으로 가다 놓쳐 오른쪽 주인은
    둘러보지도 못했다.
    """
    total = seconds * LOOKS_PER_VIEW
    count = 0
    off_person: BeaconFound | None = None
    while total > 0 and not ports.cancelled():
        t0 = ports.now()
        res, frames, n = look_beacon_sliding(ports, start, seconds, total)
        count += n
        if res is None or not res.found or not frames:
            break
        width = frames[0].shape[1]
        boxes = []
        for bgr in frames:
            box = pick_owner(ports.people(bgr), res.x_px)
            if box is not None and near_beacon(box, res.x_px):
                boxes.append(box)
        if len(boxes) >= PERSON_MIN_FRAMES:
            cut = sum(1 for b in boxes if b[0] <= EDGE_PX or b[2] >= width - 1 - EDGE_PX)
            # 화면 끝에서 잘린 상자의 가운데는 실제 사람보다 화면 안쪽이다: 빛 위치로 잰다
            x = res.x_px if cut * 2 > len(boxes) else np.median([(b[0] + b[2]) / 2 for b in boxes])
            angle = pixel_angle(float(x), width)
            who = f"빛 가진 사람 {len(boxes)}/{len(frames)}장"
            why = f"{who}, 빛 {beacon_detail(res)}, {box_detail(boxes[-1])}"
            return Look(True, angle, why, on_person=True)
        off_person = off_person or res
        total -= ports.now() - max(t0, start)
        start = ports.now()
    if off_person is None:
        return Look(False, 0.0, f"빛 못 봄 ({count}장)")
    return Look(False, 0.0, f"빛 {beacon_detail(off_person)}, 근처 사람 없음 → 무시")


# ---------- 실행 ----------


def arm_command(action: Action) -> dict[str, Any]:
    """팔이 할 일 → 팔 서비스 명령 (arm/arm_service.py 형식)."""
    if action.kind is ActionKind.ARM_POSE:
        return {"cmd": "pose", "name": action.value}
    if action.kind is ActionKind.ARM_FOLD:
        return {"cmd": "pose", "name": "fold"}
    if action.kind is ActionKind.ARM_TILT:
        return {"cmd": "tilt", "deg": action.value}
    if action.kind is ActionKind.ARM_PAN:
        return {"cmd": "pan", "pan_deg": action.value}
    raise ValueError(f"not an arm action: {action.kind}")


def do_action(ports: OwnerCallPorts, action: Action) -> bool:
    """OwnerFind가 준 일 하나. 성공이면 True."""
    if action.kind is ActionKind.CAR_TURN:
        return ports.turn(float(action.value))
    if action.kind is ActionKind.CAR_APPROACH:
        return ports.approach()
    cmd = arm_command(action)
    return ports.arm(cmd, ARM_TIMEOUTS_S[cmd["cmd"]])


def run_owner_call(
    flow: OwnerFind, ports: OwnerCallPorts, retry_left: bool = False, keep_arm: bool = False
) -> OwnerFindResult | None:
    """이리 와 한 번 (flow는 start()한 것). 결과, 멈춤으로 그만두면 None.

    팔이 실패하면(꺼짐·시간 초과) 더 하지 않고 arm_failed로 끝낸다. 빛을 못 찾으면 not_found.
    끝나면(멈춤·팔 실패 말고) 팔을 rest_pose(접기)로 둔다.
    """
    arm_failed = False
    owner_seen = False  # 다시 보기에서 빛 가진 사람을 봤다
    lost = False
    while flow.stage in (OwnerStage.SCAN, OwnerStage.VERIFY, OwnerStage.APPROACH):
        if ports.cancelled():
            flow.stop()
            return None
        if flow.check_time(ports.now()) is OwnerStage.DONE:
            break
        action = flow.next_action()
        if action is not None:
            ok = do_action(ports, action)
            if ports.cancelled():
                flow.stop()
                return None
            if ok:
                flow.action_done(ports.now())
            else:
                ports.log(f"owner call: {action.kind.value} failed")
                arm_failed = action.kind not in (ActionKind.CAR_TURN, ActionKind.CAR_APPROACH)
                flow.action_failed()
            continue
        if not flow.observing:
            ports.sleep(0.02)
            continue
        verifying = flow.stage is OwnerStage.VERIFY
        if verifying:
            look = look_verify(ports, flow.observe_from, flow.observe_s)
        else:
            look = look_scan(ports, flow.observe_from, flow.observe_s)
        if ports.cancelled():
            flow.stop()
            return None
        ports.log(f"owner call: {'verify' if verifying else 'scan'} {flow.view} → {look.info}")
        if verifying and owner_seen and not look.found:
            # 빛 없이 지금 방향을 믿고 가면 정면의 다른 사람에게 갈 수 있다 (2026-12-11 실물)
            look = look_verify(ports, ports.now(), flow.observe_s)
            if ports.cancelled():
                flow.stop()
                return None
            ports.log(f"owner call: verify again {flow.view} → {look.info}")
            if not look.found:
                flow.stop()
                lost = True
                break
        owner_seen = owner_seen or (verifying and look.on_person)
        flow.beacon_seen(look.angle_deg if look.found else None, ports.now())
    if lost:
        if not retry_left:  # 한 번 더 둘러볼 거면 팔을 든 채 둔다 (접었다 펴는 데만 몇 초)
            do_action(ports, Action(ActionKind.ARM_POSE, CALL_REST_POSE))
        return OwnerFindResult(False, OWNER_LOST, True, None)
    if arm_failed:
        assert flow.result is not None
        return replace(flow.result, reason=ARM_FAILED)
    if retry_left and look_again(flow.result, 1):
        return flow.result  # 처음부터 한 번 더 둘러본다: 팔은 든 채
    if keep_arm and flow.result is not None and flow.result.found:
        return flow.result  # 물어와가 이어서 팔을 든 채 돈다: 접었다 펴지 않는다
    for action in flow.finish_actions():
        if not ports.cancelled():
            do_action(ports, action)
    return flow.result


def finish_message(result: OwnerFindResult | None) -> tuple[str, str]:
    """끝났을 때 폰에 보낼 (state, msg)."""
    if result is None:
        return "idle", "멈췄어요"
    if result.found:
        return "arrived", "사용자 앞에 왔어요"
    if result.reason == "not_found":
        return "idle", "빛을 못 찾았어요. 워치나 폰 빛 신호를 켜고 다시 불러 주세요"
    if result.reason == OWNER_LOST:
        return "idle", "주인을 놓쳤어요. 빛 신호를 켜고 다시 불러 주세요"
    if result.reason == ARM_FAILED:
        return "idle", "팔이 응답하지 않아 주인을 찾지 못했어요"
    if result.reason == "time_limit":
        return "idle", "주인을 찾는 데 너무 오래 걸려 멈췄어요"
    return "stopped", "주인한테 가지 못하고 멈췄어요"
