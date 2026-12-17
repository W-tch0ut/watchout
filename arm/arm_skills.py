"""팔 기술 모음 — 정해진 자리가 아니라 '그때그때 주어진 좌표' 로 움직인다.

    skills = ArmSkills(bot, is_unsafe=..., should_quit=...)
    skills.pick_at((0.22, 0.03, 0.02))     # 카메라가 찾은 물체 위치 (m, 팔 받침 기준) → 집기
    skills.carry()                         # 물건을 든 채 몸 쪽으로 (차가 움직일 수 있는 자세)
    skills.handover()                      # 사람 쪽으로 뻗고 → 4초 뒤 놓기 (#304, 예전: 사람이 당기면 놓기)
    skills.fold()                          # 기본 자세: 팔은 작게 접고 그리퍼(카메라)는 앞을 봄

가르치는 고정 자세는 3개 (04_teach_poses.py): carry · look · handover. 기본 자세(접기)는 계산.
안전: 움직이는 '도중에도' 계속 is_unsafe() 확인 → 위험하면 그 자리 정지, 안전해지면 이어서.
"""

import math
import os
import time

import numpy as np

import config
from arm_ik import TICKS_PER_DEG, arm_tip, check_reach, current_urdf_deg, plan_reach
from soarm import RobotError

OPEN, CLOSE = 70, 0  # 그리퍼 % (0 = 닫힘). CLOSE 는 '끝까지 닫으려 함' → 물체에 막혀 멈춤
DESCEND_OPEN = float(
    os.environ.get("MOBILE_ARM_DESCEND_OPEN", "70")
)  # 2026-12-07 저녁: 잘 되던 15:50 설정(70%)으로 되돌림   # 물체로 내려갈 때만 최대로 벌림 (좌우 여유)
GRASP_MIN = 4.0  # 닫은 뒤 이 % 보다 덜 닫혔으면 = 무언가 끼어 있음 (단단한 물체)
GRASP_LOAD = 58  # 끝까지 닫혔어도 그리퍼 모터 힘이 이보다 크면 = 말랑한 물체를 쥐고 있음. 2026-12-02 차 위 실측: 빈손 40, 스펀지 공 76~84 → 가운데
# 단단한 물체에 막힌 뒤 '멈춘 자리보다 이만큼(%) 더 닫힌 곳' 을 목표로 = 적당히 쥐기.
# 2026-12-07: 3% 로는 리모컨이 들어 올릴 때 미끄러져 빠짐 → 8%. 힘이 너무 세면(모터 과부하 꺼짐) 줄일 것
SQUEEZE = float(os.environ.get("MOBILE_ARM_SQUEEZE", "8"))
GRIP_LOAD_MAX = (
    110  # 쥔 뒤 그리퍼 힘이 이보다 크면 조금씩 풀기 (과부하 보호 한계 약 125 보다 아래로)
)
# 닫았는데 이 % 보다 덜 닫힌 채 막힘 = 옆면이 아니라 모서리 · 윗면에 걸림 → 들지 않음 (0 = 검사 안 함)
# 2026-12-07 리모컨: 성공은 늘 약 24%, 실패 2번은 57% 에서 막힘 (GPT 상의: 45% 를 처음 기준으로)
GRASP_MAX = float(
    os.environ.get("MOBILE_ARM_GRASP_MAX", "35")
)  # 리모컨 성공 24%, 실패 43~57% 의 가운데 (2026-12-07 GPT·Claude 검토)
# 모서리에 걸리면 집게를 벌리고 팔 앞쪽(움직이는 손가락 쪽)으로 이만큼 옮겨 한 번만 다시 집기 (m)
REGRASP_DX = float(os.environ.get("MOBILE_ARM_REGRASP_DX", "1.0")) / 100
# 그리퍼 속도 (서보 단위/초). 300 이면 100% → 0% 에 약 7초 (2026-12-07 측정: 1초에 약 13%) → 조금 빠르게
GRIP_SPEED = int(
    os.environ.get("MOBILE_ARM_GRIP_SPEED", "300")
)  # 15:50 과 같은 속도 (대기 시간은 거리에 맞게 고쳐 둠)
GRIP_TORQUE = int(
    os.environ.get("MOBILE_ARM_GRIP_TORQUE", "160")
)  # 그리퍼 힘 상한 (0 = 바꾸지 않음, 원래 500). 성공 때 들고 있던 힘 122~152 → 160 (110 은 미끄러짐, 2026-12-07)
PROBE = 5.0  # 들어 올린 뒤 '정말 쥐고 있나' 확인: 이만큼 더 닫아 보고, 쑥 닫히면 빈손
PROBE_MOVE = 3.0  # 이 % 넘게 더 닫히면 = 사이에 아무것도 없음
# 서보 속도 (틱/초, 11틱≈1°). 물체 · 사람 가까이에서는 SLOW.
# 2026-12-07 떨림 시험(43_shake_test): 70 은 베이스가 '멈췄다-갔다' 를 반복하며 덜덜거림(덜컥 10번),
# 150 + 가속 10 은 0번 → SLOW 를 150 으로 (그래도 초당 약 13° 로 느림)
FAST, SLOW = 200, 150
DESCEND_SPEED = SLOW  # 가르친 자세 집기에서 쥐는 자세로 내려가는 속도 (12-11: 리모컨을 건드려 밀어서 물건 설정으로 낮출 수 있게)
# 물체 위 이 높이(잡는 높이 기준)에서 위치를 맞추고 내려감. 키 큰 물체는 MOBILE_ARM_ABOVE=0.10 처럼 높여야
# 손가락이 물체 윗면을 치지 않음 (2026-12-02 높이 7.5cm 막대가 6cm 에서 쓰러짐). 16 보정도 같은 값으로 할 것
ABOVE = float(os.environ.get("MOBILE_ARM_ABOVE", "0.06"))
# 위치 맞춤 뒤 내려가기 직전에 옆으로 더 옮기는 거리 (cm, 팔 왼쪽 + = 차 앞에서 볼 때 오른쪽).
# 2026-12-03 ㄴ자 주황 막대: 손가락이 기둥 왼쪽에 반쯤 걸려 아슬아슬 → 실물로 조정
GRIP_DY = float(os.environ.get("MOBILE_ARM_GRIP_DY", "0")) / 100
ARRIVE_DEG = 2.0  # 목표와 이만큼 안이면 도착
SAG_DEG = (
    5.0  # 멈췄는데 목표와 이만큼 안 = 팔 무게로 처진 것 → 도착으로 봄. 넘으면 '막힘' (실물로 조정!)
)
READ_FAIL_SEC = 1.0  # 모터 위치를 이 초 넘게 못 읽으면 멈추고 오류
# 움직이는 동안 관절 값을 하나도 못 읽는 일이 이만큼 이어지면 RobotError (전원·선 문제).
# 한두 번 못 읽는 것은 넘어간다. 전에는 max()가 빈 값 오류로 끝났다 (#263, 2026-12-14 실물:
# 접는 팔을 붙잡자 모터가 과부하 보호로 응답을 멈춤)
READ_LOST_S = 0.5
READ_LOST_MSG = "관절 값을 하나도 못 읽었어요 (팔 12V 전원선·3핀 케이블 확인)"


def known_error_deg(goals, pos):
    """읽힌 관절 가운데 목표와 가장 먼 차이(도). 하나도 못 읽었으면 None."""
    diffs = [abs(pos[s] - g) for s, g in goals.items() if pos.get(s) is not None]
    return max(diffs) / TICKS_PER_DEG if diffs else None


ALIGN_TRIES = 4  # 손목 카메라 위치 맞춤: 최대 몇 번 고치나
ALIGN_MAX = 0.06  # 처음 위치에서 이보다 많이 고쳐야 하면 = 엉뚱한 것을 보고 있음 → 그만
ALIGN_MIN_MOVE = (
    0.004  # 고칠 양이 0.4cm 보다 작으면 '맞음' (2026-12-07: 0.5cm 씩 왔다 갔다 하며 4번을 다 씀)
)
ALIGN_SETTLE = 0.3  # 움직인 뒤 이 초 기다렸다 보기 (흔들린 사진은 위치가 틀림)
ROLL_TRIES = 3  # 손목 방향 맞춤: 최대 몇 번 고치나
USE_ROLL = os.environ.get("MOBILE_ARM_ROLL", "1") != "0"  # 0 = 방향 맞춤 끔 (비교 시험용)
PULL_LOAD = 120  # 건네기: 부하가 기준보다 이만큼 바뀌면 '사람이 당긴다' (실물로 조정!)
PULL_HOLD = 0.3  # 그 상태가 이 초 동안 이어져야 인정 (흔들림에 속지 않게)
# 2026-12-16 (#304): 실측 45회(집게를 열지 않고 부하·관절 위치 기록)에서 당김이 부하 0~60·위치 0.1~0.4°로
# 가만·스침과 겹쳐 당김으로는 못 가름 (120 이면 한 번도 안 열림). 발표(12/18)는 '뻗고 N초 뒤 놓기'.
# "pull" 로 두면 예전 당김 방식 (발표 뒤 모터를 덜 꽉 잡게 바꾼 다음 다시 시험할 때)
HANDOVER_MODE = os.environ.get("MOBILE_ARM_HANDOVER_MODE", "time")
# 다 뻗은 뒤 놓기까지 (받는 사람이 잡을 시간)
HANDOVER_HOLD_S = float(os.environ.get("MOBILE_ARM_HANDOVER_HOLD_S", "4"))
# 놓은 뒤 집게가 이 %p 이상 벌어지면 '놓았다' (안 벌어지면 든 채 물러남). 처음엔 15 였으나 2026-12-16 사용자:
# 조금만 열려도 건넨 것으로. 2 는 위치 읽기 흔들림(1%p 안팎)만 거르는 값
HANDOVER_OPEN_MIN = 2.0
# 놓은 뒤 집게가 OPEN 에서 이 %p 안이면 '벌어졌다' (2026-12-16 사용자: 집게가 열렸는데 물어와가 실패로 끝남.
# 큰 인형은 잡은 채로도 집게가 많이 벌어져 있어 더 벌어질 곳이 거의 없음).
# 집게가 열리면 사람이 받았든 안 받았든 건넨 것으로 본다. 위치를 못 읽어도 놓으라고 보냈으니 건넨 것으로 본다
HANDOVER_OPEN_NEAR = 10.0
HANDOVER_LET_GO_S = 1.0  # 벌린 뒤 사람이 가져갈 시간. 그다음 천천히 물러남
# 내려놓기(place_at): 손끝이 목표 높이보다 이만큼(m) 넘게 위에서 멈췄으면 = 바닥 말고 다른 것(손·발 등)에
# 막힘 → 놓지 않는다. 잡을 때와 같은 높이로 내리니 물건 바닥은 목표 높이에서 바닥에 닿는다 (계산 오차 1cm 안, 2026-12-09)
PLACE_BLOCKED = 0.025
# 내려놓기 속도 (2026-12-10 실물: 예전 19.8초 → 이 값으로 14.4~16.0초 7번, 놓기까지 약 9초)
PLACE_TRANSIT = 450  # 놓을 자리 위로 가는 공중 이동 (관절 맞춤). 예전 FAST 200 은 약 10초
PLACE_OPEN_ADD = 30  # 놓을 때 지금보다 이만큼(%p)만 벌림 (끝까지 70% 는 기다림이 김)
PLACE_OPEN_SPEED = 450  # 그때 집게 속도 (예전 300)
PLACE_OPEN_MIN = 20  # 이만큼(%p)도 안 벌어지면 물건이 끼어 있을 수 있음 → 손 빼지 않고 멈춤
PLACE_LIFT_SLOW = 0.03  # 손 빼기 처음 3cm 는 SLOW (손가락이 물건을 건드리지 않게)
PLACE_LIFT_SPEED = 250  # 나머지 손 빼기 (관절 맞춤)
FIXED_POSES = ["carry", "look", "handover"]  # drive_fold(접기)는 가르치지 않아도 됨: 잰 범위로 계산


FOLD_MARGIN = 40  # 접힌 자세: 잰 범위 끝에서 이만큼(틱, 약 3.5°) 안쪽 — 끝을 누르지 않게


def _view_pitch(q_deg):
    """그리퍼(손목 카메라)가 보는 방향의 위아래 각도 (도). 0 = 정면(앞), + = 위, - = 아래"""
    from soarm.kinematics import frames

    a = frames(q_deg)[-1][1][:3, 2]
    return float(np.degrees(np.arctan2(a[2], math.hypot(a[0], a[1]))))


def _lowest_cm(q_deg):
    """팔(어깨 위쪽 부분들) 가운데 가장 낮은 곳의 높이 (cm, 받침 바닥 = 0)"""
    from soarm.kinematics import frames

    return min(f[1][2, 3] for f in frames(q_deg)[3:]) * 100


def fold_goals(bot):
    """기본(접힌) 자세의 서보 목표. 가르친 drive_fold 가 있으면 그것, 없으면 계산:
    어깨 = 범위 아래 끝(뒤로 눕힘), 팔꿈치 = 위 끝(접음) → 팔을 작게.
    손목 = 그리퍼가 config.FOLD_VIEW_PITCH_DEG 방향(기본: 정면 살짝 아래)을 보게 계산 → 주변 살피기"""
    entry = bot.poses().get("drive_fold")
    if entry is not None:
        from soarm.robot import POSE_FORMAT, _decode

        raw = _decode(entry.get("positions"), entry.get("format") == POSE_FORMAT)
        return {sid: raw[sid] for sid in range(1, 6)}
    from arm_ik import TICKS_PER_DEG, urdf_deg_to_raw
    from soarm.driver_sdk import JOINT_LIMITS as lim

    deg = lambda raw: (raw - 2048) / TICKS_PER_DEG  # noqa: E731
    sh, el = deg(lim[2]["min"] + FOLD_MARGIN), deg(lim[3]["max"] - FOLD_MARGIN)
    w_lo, w_hi = deg(lim[4]["min"] + FOLD_MARGIN), deg(lim[4]["max"] - FOLD_MARGIN)
    # 손목을 바꾸면 보는 방향이 같은 양만큼 반대로 바뀐다 → 두 번 맞춰 보면 정확
    w = 0.0
    for _ in range(3):
        w += _view_pitch([0, sh, el, w, 0]) - config.FOLD_VIEW_PITCH_DEG
    w = max(w_lo, min(w_hi, w))
    return {
        1: 2048,  # 베이스: 정면
        2: urdf_deg_to_raw(2, sh),  # 어깨: 뒤로 눕힘
        3: urdf_deg_to_raw(3, el),  # 팔꿈치: 끝까지 접음
        4: urdf_deg_to_raw(4, w),  # 손목: 그리퍼가 앞을 보게
        5: 2048,
    }  # 손목 비틀기: 가운데 (카메라 똑바로, 케이블 꼬임 방지)


FOLD_ORDERS = [  # 접는 순서 후보 (관절 번호 묶음)
    [[4], [3], [1, 2, 5]],  # 손목 → 팔꿈치 → 어깨
    [[3], [4], [1, 2, 5]],  # 팔꿈치 → 손목 → 어깨
    [[1, 2, 5], [3], [4]],  # 어깨 → 팔꿈치 → 손목
    [[3, 4], [1, 2, 5]],  # 팔꿈치·손목 → 어깨
    [[1, 2, 5], [3, 4]],  # 어깨 → 팔꿈치·손목
    [[1, 2, 3, 4, 5]],  # 한꺼번에 (같은 시간에 도착 → 위로 덜 솟음, 2026-12-07)
]


def _highest_cm(q_deg):
    """팔 가운데 가장 높은 곳의 높이 (cm, 받침 바닥 = 0)"""
    from soarm.kinematics import frames

    return max(f[1][2, 3] for f in frames(q_deg)[3:]) * 100


FOLD_SAFE_CM = 0.0  # 접는 동안 팔이 이 높이(받침 바닥) 아래로만 안 내려가면 '안전'
FOLD_SLACK_CM = 4.0  # 가장 덜 내려가는 순서보다 이만큼까지 더 내려가는 건 허용 (대신 위로 덜 솟게)


CAR_LOW_CM = 4.0  # 12-14 영상: 이 높이(받침 바닥 기준) 아래에서
CAR_CLEAR_CM = 15.0  # 팔 받침 앞 이 거리보다 차 쪽으로 오면 차 앞 깊이 카메라(렌즈 앞 11.5 · 높이 -3.5cm) · 차 윗면에 닿을 수 있음


class CarZoneError(ValueError):
    """차 앞 카메라 · 차체 쪽으로 휘지 않는 순서가 없음"""


def _car_clear_cm(q_deg):
    """손목부터 손끝까지 점들 중 CAR_LOW_CM 아래인 점의 '앞 거리' 최솟값 (cm). 낮은 점이 없으면 99"""
    from soarm.kinematics import frames

    pts = [f[1][:3, 3] * 100 for f in frames(q_deg)[2:]]
    pts += [
        (p + q) / 2 for p, q in zip(pts, pts[1:], strict=False)
    ]  # GPT 리뷰: 관절 사이 막대 가운데도 봄
    xs = [p[0] for p in pts[1:] if p[2] < CAR_LOW_CM]
    return min(xs) if xs else 99.0


def safest_fold_order(start_raw, goal_raw, avoid_car=False):
    """여러 순서를 계산으로 미리 움직여 보고 고른다.
    ① 팔이 바닥 쪽으로 위험하게 내려가지 않는 순서들 중에서
    ② 위로 가장 덜 솟는 순서 (2026-12-07 영상: '어깨 먼저' 는 팔이 쭉 뻗은 채 위로 섰다가 접혀 10초 걸림)
    avoid_car (12-14 영상 · GPT 상의, 옮겨 집기 이동에서만 켬): 낮은 곳에서 손끝이 차 쪽으로 휘는 순서는 뺌
    — 곰인형 위 → 22cm 재는 자세에서 '손목 먼저' 가 손끝을 앞 22 → 7cm 로 휘게 해 차 앞 카메라에 닿음.
    안전한 순서가 없으면 CarZoneError (움직이지 않음)
    반환: (순서, 가장 낮은 곳 cm)"""
    from arm_ik import TICKS_PER_DEG

    to_q = lambda raw: np.array([(raw[s] - 2048) / TICKS_PER_DEG for s in range(1, 6)])  # noqa: E731
    cands = []  # (순서, 가장 낮은 곳, 가장 높은 곳)
    orders = FOLD_ORDERS
    if avoid_car:
        need = (
            min(_car_clear_cm(to_q(start_raw)), _car_clear_cm(to_q(goal_raw)), CAR_CLEAR_CM) - 0.5
        )
        orders = []
        for order in FOLD_ORDERS:
            q, clear = to_q(start_raw), 99.0
            for group in order:
                tgt = q.copy()
                for s in group:
                    tgt[s - 1] = (goal_raw[s] - 2048) / TICKS_PER_DEG
                for t in np.linspace(0, 1, 40):  # 촘촘히 (GPT: 점 사이를 놓치지 않게)
                    clear = min(clear, _car_clear_cm(q + (tgt - q) * t))
                q = tgt
            if clear >= need:
                orders.append(order)
        if not orders:
            raise CarZoneError(
                f"어느 순서로 가도 팔이 차 앞 카메라 쪽(받침 앞 {need:.0f}cm 안 · 높이 {CAR_LOW_CM:g}cm 아래)으로 휘어요"
            )
    for order in orders:
        q, low, high = to_q(start_raw), 99.0, -99.0
        for group in order:
            tgt = q.copy()
            for s in group:
                tgt[s - 1] = (goal_raw[s] - 2048) / TICKS_PER_DEG
            for t in np.linspace(0, 1, 20):  # 가는 길을 20토막으로 나눠 미리 계산
                qq = q + (tgt - q) * t
                low, high = min(low, _lowest_cm(qq)), max(high, _highest_cm(qq))
            q = tgt
        cands.append((order, low, high))
    best_low = max(c[1] for c in cands)  # 가장 덜 내려가는 순서의 '가장 낮은 곳'
    floor = min(best_low, max(FOLD_SAFE_CM, best_low - FOLD_SLACK_CM))
    ok = [c for c in cands if c[1] >= floor - 0.3]  # 안전한 순서들
    order, low, _ = min(ok, key=lambda c: c[2])  # 그중 위로 가장 덜 솟는 것 (같으면 앞 후보)
    return order, low


def _joint_gaps(goals, pos):
    """관절마다 '지금 - 목표' (°) 를 한 줄로. 예) '1:-0.4 2:+4.8 3:+1.2' (+ = 목표보다 큰 쪽에 섬)
    기록만 한다 — 이 값으로 도착 · 막힘을 정하지 않음 (2026-12-15)"""
    return " ".join(
        f"{s}:{(pos[s] - g) / TICKS_PER_DEG:+.1f}"
        for s, g in sorted(goals.items())
        if pos.get(s) is not None
    )


class Stopped(Exception):
    """비상정지 등으로 그만둠"""


def _handover_opened(before, now):
    """건네기에서 집게가 벌어졌나 (#304 뒤 2026-12-16 사용자 결정: 열리면 받았든 안 받았든 건넨 것).
    - 위치를 못 읽음(None) → 놓으라고 보냈으니 벌어진 것으로 본다
    - OPEN 근처(HANDOVER_OPEN_NEAR 안)까지 왔음 → 벌어짐 (잡을 때 이미 많이 벌어져 있던 큰 인형)
    - 처음보다 조금이라도(HANDOVER_OPEN_MIN 2%p 이상) 더 벌어짐 → 벌어짐
    그 밖(처음 자리에서 거의 안 움직임 = 물건이 끼었거나 집게가 막힘)만 안 벌어진 것이다."""
    if now is None:
        return True
    return now >= OPEN - HANDOVER_OPEN_NEAR or now - before >= HANDOVER_OPEN_MIN


class ArmSkills:
    def __init__(
        self,
        bot,
        is_unsafe=lambda: False,
        should_quit=lambda: False,
        log=print,
        sim=None,
        aligner=None,
    ):
        self.bot = bot
        self.sim = sim  # 시험용 가상 세계 (가짜 팔일 때만): sim.grasp(xyz) · sim.pulled()
        self.aligner = aligner  # 손목 카메라 위치 맞추기 (vision.grip_align). 없으면 안 맞춤
        self.is_unsafe = is_unsafe  # True = 잠깐 멈춤 (사람이 가까움, 차가 움직임 등)
        self.should_quit = should_quit  # True = 완전히 그만 (비상정지)
        self.log = log
        self.holding = False  # 지금 물건을 들고 있나
        self.fail_reason = ""  # 마지막 pick_at 이 실패한 이유 (성공이면 "") — 시험 기록용
        self.align_cm = None  # 마지막 위치 맞춤에서 처음 자리보다 고친 거리 (cm, 안 했으면 None)
        self.on_align_step = None  # 집기 시험에서 회차별 위치 보정을 기록한다
        self.roll_deg = 0.0  # 지금 손목 회전 각도 (reach 가 기본으로 씀). pick_at 마다 0 에서 시작
        self.use_roll = USE_ROLL  # False = 방향 맞춤 끔 (켜고 끈 성공률 비교용, 26 --no-roll)
        self.obj_angle = None  # 마지막 방향 맞춤에서 처음 잰 물체 어긋남 (°, 기록용)

    # ── 기본: 목표까지 안전하게 이동 ───────────────────────────────────────
    def _move(
        self, goals, label, speed=FAST, timeout=None, allow_block=False, *, start_positions=None
    ):
        """서보 목표 {id: 값} 로 이동. 도중에 위험하면 멈췄다가 안전해지면 다시 출발.
        반환: "arrived"(도착) / "blocked"(막혀 멈춤 — allow_block=True 일 때만).
        시간 초과 · 위치 읽기 실패 · (allow_block 아닐 때) 막힘 → 팔을 그 자리에 세우고 RobotError.
        (2026-12-07 GPT·Claude 리뷰: 예전엔 막혀도 시간이 다 돼도 그냥 다음 동작으로 넘어갔다)"""

        def send():
            self._check_quit()  # 멈춤 뒤에 새 목표를 보내지 않게 (보내기 전에 먼저 확인, #219)
            self.bot._move_positions(dict(goals), speed)

        if timeout is None:  # 움직일 양 ÷ 속도 + 여유 (먼 길도 끝까지 기다림)
            pos = start_positions
            if pos is None or any(pos.get(sid) is None for sid in goals):
                pos = self.bot.positions()  # 첫 읽기가 불완전하면 시간 제한 계산 전에 한 번 더 읽음
            far = max(
                (abs(g - pos[s]) for s, g in goals.items() if pos.get(s) is not None), default=0
            )
            top = (
                max(speed.values()) if isinstance(speed, dict) else speed
            )  # 관절마다 속도면 가장 빠른 것 = 가장 먼 관절
            timeout = 8.0 + (far / top * 1.5 if top else 0)
        t0 = time.monotonic()  # 걸린 시간 기록용 (도착 줄에 찍음)
        self._wait_until_safe(label)
        send()
        goals = dict(self.bot._goals)  # 범위 안으로 잘린 실제 목표
        deadline, still_since, prev = time.time() + timeout, None, None
        missing_since = None  # 위치를 못 읽기 시작한 때
        last = {}  # 관절마다 마지막으로 읽은 위치 (못 읽을 때 고정용)
        while True:
            self._check_quit()
            if self.is_unsafe():
                self.bot.stop(keep_grip=True)  # 잠깐 멈춤: 팔만 세우고 물건은 계속 쥔다
                self._wait_until_safe(label)
                self._check_quit()  # 다시 출발하기 직전에도 비상정지 확인 (GPT 3차 리뷰)
                send()
                deadline, still_since, prev = time.time() + timeout, None, None
                continue
            pos = self.bot.positions()
            last.update({s: p for s, p in pos.items() if p is not None})
            missing = [s for s in goals if pos.get(s) is None]
            if missing:  # ③ 못 읽은 관절이 있으면 도착 판단을 하지 않음
                missing_since = missing_since or time.time()
                # 하나도 못 읽음 = 전원·케이블 문제일 가능성이 큼 → 더 빨리 멈추고 원인을 알린다 (#263)
                if len(missing) == len(goals) and time.time() - missing_since > READ_LOST_S:
                    self.bot.stop(keep_grip=True)
                    self._hold_arm(goals, last)
                    raise RobotError(READ_LOST_MSG)
                if time.time() - missing_since > READ_FAIL_SEC:
                    self._hold_arm(goals, last)
                    raise RobotError(
                        f"{label}: 모터 {missing} 위치를 {READ_FAIL_SEC:.0f}초 넘게 못 읽음 → 멈춤. 케이블 확인"
                    )
                if time.time() > deadline:  # 읽기가 끊겼다 이어졌다 해도 시간 초과는 지킨다
                    self._hold_arm(goals, last)
                    raise RobotError(f"{label}: 시간 초과 (위치 읽기 불안정) → 멈춤")
                prev, still_since = None, None
                time.sleep(0.05)
                continue
            missing_since = None
            err = max(abs(pos[s] - g) for s, g in goals.items()) / TICKS_PER_DEG
            if err <= ARRIVE_DEG:
                break
            if prev and all(abs(pos[s] - prev[s]) <= 2 for s in goals):
                still_since = still_since or time.time()
                if time.time() - still_since > 0.7:  # ② 막혀서 안 움직임 (물체 · 바닥 등)
                    self._hold_arm(goals, last)  # 계속 밀지 않게 그 자리에 고정
                    gaps = _joint_gaps(
                        goals, pos
                    )  # 12-15: 어느 관절이 몇 ° 모자란지 (처짐 기준을 실물로 정하려고)
                    if err <= SAG_DEG:  # 조금 모자람 = 팔 무게로 처짐 → 도착으로 봄
                        self.log(
                            f"  → {label} ({time.monotonic() - t0:.1f}s, 처짐 {err:.1f}° 를 도착으로 봄) 관절별(°): {gaps}"
                        )
                        return "arrived"
                    if allow_block:
                        self.log(
                            f"  → {label} (막혀서 멈춤, 남은 차이 {err:.1f}°) 관절별(°): {gaps}"
                        )
                        return "blocked"
                    self.log(f"  ✗ {label} 막힘 관절별(°): {gaps}")
                    raise RobotError(
                        f"{label}: 팔이 막혀서 멈춤 (남은 차이 {err:.1f}°). 주변에 걸린 것이 있는지 확인"
                    )
            else:
                still_since = None
            prev = pos
            if time.time() > deadline:  # ② 시간 초과는 언제나 멈춤
                self._hold_arm(goals, last)
                self.log(f"  ✗ {label} 시간 초과 관절별(°): {_joint_gaps(goals, pos)}")
                raise RobotError(f"{label}: 시간 초과 (남은 차이 {err:.1f}°) → 멈춤")
            time.sleep(0.05)
        self.log(f"  → {label} ({time.monotonic() - t0:.1f}s)")
        return "arrived"

    def _hold_arm(self, goals, last=None):
        """움직이던 관절만 지금 자리를 목표로 → 더 밀지 않음. 그리퍼(6)는 건드리지 않는다
        (bot.stop() 은 그리퍼 목표도 지금 자리로 바꿔 쥐는 힘이 빠짐 → 들고 있던 물건을 놓칠 수 있음).
        지금 위치를 못 읽는 관절은 마지막으로 읽은 위치를 목표로 (안 그러면 예전 목표로 계속 감 — GPT 2차 리뷰)"""
        for s in goals:
            if s == 6:
                continue
            p = self.bot.driver.get_position(s)
            p = p if p is not None else (last or {}).get(s)
            if p is not None:
                self.bot.driver.set_position(s, p)
            self.bot._goals.pop(s, None)

    def pose(self, name, speed=FAST):
        """가르쳐 둔 고정 자세로 (그리퍼는 그대로)"""
        entry = self.bot.poses().get(name)
        if entry is None:
            raise RobotError(f"자세 '{name}' 이 없습니다 → scripts/04_teach_poses.py 로 가르치기")
        from soarm.robot import POSE_FORMAT, _decode

        raw = _decode(entry.get("positions"), entry.get("format") == POSE_FORMAT)
        start = self.bot.positions()
        goals = {
            sid: raw.get(sid, start.get(sid)) for sid in range(1, 6)
        }  # 저장되지 않은 관절은 지금 자리
        if any(value is None for value in goals.values()):
            raise RobotError(f"{name}: 저장된 자세에 없는 관절의 위치를 읽지 못함 → 멈춤")
        self._move(goals, name, speed, start_positions=start)

    def reach(self, xyz, speed=FAST, label=None, allow_block=False, roll=None):
        """손끝을 좌표 xyz (m) 로. 닿지 않으면 RobotError.
        allow_block=True: 물체 · 바닥에 닿아 멈추는 게 정상인 동작 (집으러 내려가기, 내려놓기)
        roll: 손목 회전 각도(°). 안 주면 지금 각도(self.roll_deg) 유지 → 방향 맞춘 뒤 내려가도 안 풀림"""
        if roll is not None:
            self.roll_deg = float(roll)
        goals = plan_reach(self.bot, xyz, self.roll_deg)
        if goals is None:
            raise RobotError(
                f"닿을 수 없는 곳 {tuple(round(v, 3) for v in xyz)}: {check_reach(xyz)[1]}"
            )
        return self._move(
            goals,
            label or f"({xyz[0] * 100:.0f}, {xyz[1] * 100:.0f}, {xyz[2] * 100:.0f})cm",
            speed,
            allow_block=allow_block,
        )

    def grip(self, percent, speed=GRIP_SPEED):
        self._check_quit()
        self._wait_until_safe("그리퍼")
        before = self.bot.driver.get_position(6) if not self.sim else None
        if not self.sim and GRIP_TORQUE > 0:
            # 그리퍼 힘 상한(RAM 48번 칸)을 과부하 보호(약 125, 2초) 아래로 묶음 → 쥐는 순간 힘 500 으로 솟아
            # 모터가 스스로 꺼지는 일을 처음부터 막음 (2026-12-07 저녁 2번: 23% 로 잘 쥐고도 꺼져서 놓침).
            # 리모컨을 들고 있는 데 드는 힘은 40~90, 빈 집게가 움직이는 데 약 80 → 120 이면 충분
            self.bot.driver._write_u16(6, 48, GRIP_TORQUE)
        self.bot.gripper(percent, speed=speed)
        # 기다리는 시간 = 움직일 거리 ÷ 속도 + 여유. 예전엔 늘 4초라, 100% 벌린 뒤 닫으면 다 닫기도 전에
        # 4초가 끝나 '57% 에서 막힘' 으로 착각 → 조금 닫고 다시 벌리기를 반복 (2026-12-07, 실험으로 확인)
        goal = self.bot._goals.get(6)
        far = abs(goal - before) if (before is not None and goal is not None) else 0
        self._wait_grip(
            timeout=max(4.0, far / max(speed, 1) * 1.5 + 1.0)
        )  # 기다리는 동안에도 비상정지 확인
        self._check_quit()
        self._sleep(0.2)

    def _wait_grip(self, timeout):
        """그리퍼가 목표에 닿거나 (물체에 막혀) 0.5초 멈출 때까지 기다린다.
        0.05초마다 비상정지를 확인 — 예전엔 bot.wait_until_settled 로 최대 4초 동안 확인을 못 했다
        (손이 끼어 비상정지를 눌러도 늦게 멈춤, 2026-12-07 GPT·Claude 리뷰)
        is_unsafe() 는 일부러 확인하지 않는다: 사람이 여럿 있으면 '가까움' 이 자주 켜져 집기가
        중간에 자꾸 끊길 수 있음 → 닫기는 끝까지, 위험할 땐 비상정지로 (2026-12-07 사용자 결정)"""
        goal = self.bot._goals.get(6)
        tol = 0.5 * TICKS_PER_DEG  # 0.5° (wait_until_settled 와 같은 기준)
        deadline, prev, still_since = time.time() + timeout, None, None
        while time.time() < deadline:
            self._check_quit()
            p = self.bot.driver.get_position(6)
            if p is not None and goal is not None and abs(p - goal) <= tol:
                return
            if p is not None and prev is not None and abs(p - prev) <= 2:
                still_since = still_since or time.time()
                # 물체에 막혀 멈춤 = 쥔 상태. 힘 상한을 낮춰 두면 출발이 느릴 수 있어 처음 1초는 '멈춤' 으로 안 봄
                if time.time() - still_since >= 0.5 and time.time() > deadline - timeout + 1.0:
                    return
            else:
                still_since = None
            prev = p
            time.sleep(0.05)

    def _ease_grip(self):
        """단단한 물체에 막혀 멈췄으면 목표를 '멈춘 자리 - SQUEEZE %' 로 바꿔 적당한 힘으로 쥔다.
        2026-12-02: 목표 0% 인 채 11% 에서 막혀 힘 500(최대)으로 계속 밀다가 그리퍼 모터가
        과부하 보호로 스스로 토크를 꺼서 들어 올리는 중에 물체를 놓침"""
        if self.sim:
            return
        pct = self.bot.gripper_percent()
        if pct is None or pct <= GRASP_MIN:  # 끝까지 닫힘 = 빈손이거나 말랑한 물체 → 그대로
            return
        self._check_quit()  # 더 닫으라고 보내기 직전에도 비상정지 확인
        target = max(pct - SQUEEZE, 0.0)
        self.bot.gripper(target, speed=300)
        self._sleep(0.4)  # 힘이 줄어들 시간
        load = self.bot.gripper_load()
        self.log(f"  그리퍼 {pct:.0f}% 에서 막힘 → 목표 {target:.0f}% 로 (힘 {load})")
        if (
            load is not None and load > 2 * GRIP_LOAD_MAX
        ):  # 너무 셈 (2026-12-07 힘 476 → 1% 씩 풀다 과부하로 꺼짐)
            # → 막힌 자리보다 3% 더 풀기. 2026-12-07 저녁: 막힌 자리(23%)까지만 풀었더니 힘이 500 그대로
            #   → 읽기도 끊겨(None) 풀기를 멈춤 → 과부하로 모터가 꺼져 리모컨을 놓침
            target = pct + 3.0
            self.bot.gripper(target, speed=300)
            self._sleep(0.3)
            load = self._read_load()
            self.log(f"    힘이 너무 셈 → 막힌 자리 {target:.0f}% 로 바로 풂 (힘 {load})")
        # 힘이 보호 한계 가까우면 1% 씩 풀기. 그리퍼 모터는 '최대 힘의 25%(측정값 약 125)를 2초 넘으면'
        # 스스로 꺼짐 (EEPROM 36번 = 25). 2026-12-07 꽉 쥐기 8% + 낮게 잡기 → 힘 172 → 과부하 오류(32)로 꺼짐
        for _ in range(int(SQUEEZE)):
            if load is not None and load <= GRIP_LOAD_MAX:
                break
            target += 1.0 if load is not None else 2.0  # 힘을 못 읽으면 (세다고 보고) 더 크게 풂
            self.bot.gripper(target, speed=300)
            self._sleep(0.25)
            load = self._read_load()
            self.log(f"    힘 줄이기 → 목표 {target:.0f}% (힘 {load})")

    def _read_load(self, tries=3):
        """그리퍼 힘 읽기. 통신이 한 번 끊겨 None 이 와도 몇 번 다시 읽음"""
        for _ in range(tries):
            load = self.bot.gripper_load()
            if load is not None:
                return load
            time.sleep(0.03)
        return None

    def _edge_caught(self):
        """닫은 직후(힘 조절 전) 너무 덜 닫혔나. 반환: 막힌 % (모서리 걸림) / None (정상 · 검사 안 함).
        예전엔 57% 에서 막혀도 모터 힘만 보고 '잡음' 으로 들어 올려 빠짐 (2026-12-07, 2번)"""
        if self.sim or GRASP_MAX <= 0:
            return None
        pct = self.bot.gripper_percent()
        if pct is None or pct <= GRASP_MAX:
            return None
        self.log(
            f"  ✗ {pct:.0f}% 에서 막힘 (제대로 쥐면 {GRASP_MAX:.0f}% 보다 더 닫힘) → 모서리에 걸림, 들지 않음"
        )
        return pct

    def _holding(self, when=""):
        """그리퍼에 무언가 있나: ① 덜 닫힘(단단한 물체) 또는 ② 끝까지 닫혔어도 모터가 세게 누르는 중(말랑한 물체).
        반환: (잡았나, 그리퍼 %). 2026-12-01 스펀지 공을 들고도 1% 까지 닫혀 '빈손' 으로 놓아 버린 일 때문"""
        pct = None
        for _ in range(3):  # 통신이 한 번 끊겨도 '0% = 빈손' 으로 착각하지 않게
            pct = self.bot.gripper_percent()
            if pct is not None:
                break
            time.sleep(0.03)
        pct = pct or 0.0
        load = getattr(self.bot, "gripper_load", lambda: None)()  # 가짜 팔 등 못 읽으면 None
        held = pct > GRASP_MIN or (load is not None and load > GRASP_LOAD)
        self.log(
            f"  그리퍼 {when}: {pct:.0f}% 닫힘 정도, 모터 힘 {load if load is not None else '?'} "
            f"(기준 {GRASP_LOAD}) → {'잡음' if held else '빈손'}"
        )
        return held, pct

    def still_holding(self, when="들어 올린 뒤"):
        """들고 있는 중에 정말 쥐고 있나 다시 확인.
        단단한 물체는 '막힌 자리 - SQUEEZE' 를 목표로 바꿔 두므로, 물체가 빠져도 집게가 그 자리에 멈춰
        '덜 닫힘 = 잡음' 으로 착각한다 (2026-12-07 리모컨: 놓쳤는데 성공으로 기록, 힘은 76 → 20 으로 떨어짐).
        그래서 힘이 약하면 PROBE(5%) 만큼 더 닫아 보고, 쑥 닫히면 빈손으로 본다. 끝나면 목표는 원래대로."""
        held, pct = self._holding(when)
        if self.sim or not held:
            return held
        load = getattr(self.bot, "gripper_load", lambda: None)()
        if load is not None and load > GRASP_LOAD:  # 세게 누르는 중 = 확실히 쥐고 있음
            return True
        self._check_quit()
        self.bot.gripper(max(pct - PROBE, 0.0), speed=300)  # 조금 더 닫아 보기
        self._sleep(0.5)
        now = self.bot.gripper_percent()
        moved = (pct - now) if now is not None else 0.0
        self.bot.gripper(pct, speed=300)  # 원래 목표로 (계속 세게 누르지 않게)
        self._sleep(0.2)
        if moved > PROBE_MOVE:
            self.log(f"  ✗ {when}: 더 닫아 보니 {moved:.0f}% 쑥 닫힘 → 빈손 (물체가 빠짐)")
            return False
        self.log(f"  ✓ {when}: 더 닫아 봐도 {moved:.1f}% 만 움직임 → 쥐고 있음")
        return True

    # ── 기술 ─────────────────────────────────────────────────────────────
    def align(self, x, y, z, names):
        """손목 카메라로 물체가 집게 정중앙 아래에 오게 고친다 (물체 위 ABOVE 높이에서).
        반환: 고친 (x, y) / None = 손목 카메라에 물체가 안 보임 (위치가 크게 틀림 → 집지 않음)
        손목 각도별 보정(by_roll)이 있으면 지금 손목 각도에 맞춘 보정값으로 (vision/orient.calib_at_roll)"""
        from vision.orient import calib_at_roll

        base = getattr(self.aligner, "calib", None)
        eff = calib_at_roll(base, self.roll_deg)
        if eff is None:
            return self._align(x, y, z, names, rotate=True)
        self.aligner.calib = eff  # 이번 맞춤 동안만
        try:
            return self._align(x, y, z, names, rotate=False)  # 그 각도에서 잰 J 라 돌릴 필요 없음
        finally:
            self.aligner.calib = base

    def _align(self, x, y, z, names, rotate=True):
        x0, y0 = x, y
        prev, damp = None, 1.0  # 지난번 고친 방향, 줄이는 비율
        for i in range(1, ALIGN_TRIES + 1):
            self._sleep(ALIGN_SETTLE)  # 팔 흔들림이 멎은 뒤의 새 사진으로
            k = (getattr(self.aligner, "calib", None) or {}).get(
                "roll_k"
            ) or 0.0  # 손목이 돌았으면 카메라 화면도 돌아 있음
            rot = k * self.roll_deg if rotate else 0.0
            move = (
                self.aligner.step(names, math.atan2(y, x), img_rot_deg=rot)
                if rot  # 손목 돈 뒤
                else self.aligner.step(names, math.atan2(y, x))
            )  # 예전과 똑같이
            if move is None:
                self._record_alignment(i, None, x - x0, y - y0, "not_found")
                self.log("  ✗ 손목 카메라에 물체가 안 보임")
                self.fail_reason = f"카메라에 안 보임 ({i}번째 사진)"
                return None
            if prev is not None and move[0] * prev[0] + move[1] * prev[1] < 0:
                damp *= 0.5  # 방향이 뒤집힘 = 지나쳤음 → 다음부터 절반만 (왔다 갔다 막기)
            move = (move[0] * damp, move[1] * damp)
            if (
                math.hypot(*move) < ALIGN_MIN_MOVE
            ):  # 너무 작은 고침 = 사진 흔들림 · 모터 헐거움 수준 → 맞은 것으로
                self._record_alignment(i, move, x - x0, y - y0, "aligned")
                self.align_cm = round(math.hypot(x - x0, y - y0) * 100, 1)
                self.log(f"  ✓ 위치 맞춤 끝 (처음 위치에서 {self.align_cm:.1f}cm 고침)")
                return x, y
            prev = move
            x, y = x + move[0], y + move[1]
            self.align_cm = round(math.hypot(x - x0, y - y0) * 100, 1)
            if self.align_cm > ALIGN_MAX * 100:  # 너무 많이 고쳐야 함 = 다른 것을 보고 있음
                self._record_alignment(i, move, x - x0, y - y0, "limit")
                self.log(f"  ✗ 위치 차이가 {ALIGN_MAX * 100:.0f}cm 넘음 → 집지 않음")
                self.fail_reason = (
                    f"위치 차이 {self.align_cm:.1f}cm > {ALIGN_MAX * 100:.0f}cm ({i}번째)"
                )
                return None
            self._record_alignment(i, move, x - x0, y - y0, "move")
            self.reach(
                (x, y, z + ABOVE),
                SLOW,
                f"위치 맞춤 {i} ({move[0] * 100:+.1f}, {move[1] * 100:+.1f})cm",
            )
        self.log("  ~ 위치 맞춤 횟수 끝 (마지막 위치로 집기)")
        return x, y

    def _record_alignment(self, step, move, offset_x, offset_y, decision):
        on_align_step = getattr(self, "on_align_step", None)
        if on_align_step is not None:
            on_align_step(
                {
                    **(getattr(self.aligner, "last_measurement", None) or {}),
                    "step": step,
                    "decision": decision,
                    "delta_cm": [100 * d for d in move] if move is not None else None,
                    "offset_cm": [100 * offset_x, 100 * offset_y],
                    "distance_cm": 100 * math.hypot(offset_x, offset_y),
                    "wrist_roll_deg": self.roll_deg,
                }
            )

    def align_roll(self, x, y, z, names, roll_now=None):
        """물체 '긴 축' 에 집게 손가락이 직각으로 닫히도록 손목을 돌린다 (물체 위 ABOVE 높이, 제자리에서).
        반환: 맞춘 손목 각도(°) / None = 돌리지 않음 (보정 없음 · 각도를 못 잼 · 동그란 물체 → 집기는 계속)"""
        from vision.orient import MIN_ELONG, ROLL_DONE, roll_target

        roll = self.roll_deg if roll_now is None else float(roll_now)
        calib = getattr(self.aligner, "calib", None)
        if not calib or not calib.get("roll_k"):
            self.log("  (손목 회전 보정 없음 → 방향 맞춤 건너뜀. scripts/41_roll_calib.py)")
            return None
        for i in range(1, ROLL_TRIES + 1):
            self._sleep(ALIGN_SETTLE)  # 흔들림이 멎은 뒤의 사진으로
            got = self.aligner.angle(names)
            if got is None:
                self.log("  ~ 물체 방향을 잴 수 없음 → 손목 그대로")
                return None
            ang, elong = got
            if elong < MIN_ELONG:
                self.log(f"  ~ 동그란 물체 (길쭉함 {elong:.2f}) → 손목 그대로")
                return None
            from vision.orient import calib_at_roll

            target, err = roll_target(
                ang, roll, calib_at_roll(calib, roll) or calib
            )  # 손목 각도별 보정이 있으면 그 각도의 '잘 집는 방향'

            if i == 1:
                self.obj_angle = round(err, 1)
            if abs(err) <= ROLL_DONE:
                self.log(f"  ✓ 방향 맞춤 끝 (손목 {roll:+.0f}°, 남은 차이 {err:+.0f}°)")
                return roll
            roll = target
            self.reach(
                (x, y, z + ABOVE),
                SLOW,
                f"방향 맞춤 {i}: 손목 {roll:+.0f}° (어긋남 {err:+.0f}°)",
                roll=roll,
            )
        self.log(f"  ~ 방향 맞춤 횟수 끝 (손목 {roll:+.0f}°)")
        return roll

    def pick_at(self, xyz, names=None, roll=0.0):
        """물체 위치 xyz 에서 집기. 성공하면 True (실제로 무언가 잡혔는지 그리퍼로 확인).
        names 를 주고 손목 카메라 보정이 되어 있으면, 내려가기 전에 손목 카메라로 위치를 맞춘다.
        roll = 처음 손목 각도(°). 기본 0 = 정면 (위치 보정도 0° 에서 했음). 46 집기 화면의 '손목 돌린 과제' 용"""
        x, y, z = xyz
        self.fail_reason, self.align_cm, self.obj_angle = "", None, None  # 이번 시도 기록 새로
        self.roll_deg = float(roll)
        ok, why = check_reach((x, y, z + ABOVE))
        if not ok:
            self.log(f"  ✗ 집기 불가: {why}")
            self.fail_reason = f"닿지 않음: {why}"
            return False
        self.grip(OPEN)
        self.reach((x, y, z + ABOVE), FAST, "물체 위")
        if names and self.aligner is not None and self.aligner.ready:
            # 방향 먼저 → 위치 (2026-12-07): 긴 물체는 '머리 끝' 을 기준점으로 쓰는데, 물체가 보정 때와 다른 각도면
            # 끝이 가운데에서 10cm 떨어져 있어 위치가 크게 틀림 (30° 돌려 놓자 6cm 넘게 엇나가 멈춤).
            # 방향은 어디서든 잴 수 있으니 먼저 손목을 돌려 보정 때와 같은 모습으로 만든 뒤 위치를 맞춤
            if getattr(self, "use_roll", USE_ROLL):  # 길쭉한 물체면 손목을 돌려 방향 맞춤
                self.align_roll(x, y, z, names)
            fixed = self.align(x, y, z, names)
            if fixed is None:
                return False
            x, y = fixed
            if GRIP_DY:  # 옆으로 조금 옮겨 손가락이 기둥 가운데를 쥐게
                y += GRIP_DY
                self.reach((x, y, z + ABOVE), SLOW, f"옆으로 {GRIP_DY * 100:+.1f}cm")
            xyz = (x, y, z)
        if not self.sim and DESCEND_OPEN > OPEN:  # 내려가기 직전에 집게를 더 크게 벌림
            # 2026-12-07 사진: 70% 로 벌리면 리모컨(폭 약 5cm)보다 조금만 넓어, 1cm 만 어긋나도
            # 움직이는 손가락이 리모컨 '위' 에 얹힌 채 닫혀 힘 476 → 과부하로 꺼짐. 더 벌리면 좌우 여유가 커짐
            self.grip(DESCEND_OPEN)
        self.reach(
            (x, y, z), SLOW, "물체 높이", allow_block=True
        )  # 물체 · 바닥에 닿으면 거기서 집기
        self.grip(CLOSE)
        # REGRASP_DX = 0 이면 다시 잡기 안 함 (2026-12-08: 옮기는 동안 열린 손가락이 리모컨을 끌고 감 → 실패로 기록)
        for i, again in enumerate((True, False) if REGRASP_DX > 0 else (False,)):
            stuck = self._edge_caught()
            if i == 0 and getattr(
                self, "on_first_close", None
            ):  # 처음 닫은 순간 사진 (다시 벌리기 전)
                self.on_first_close(stuck)
            if stuck is None:
                break  # 정상으로 닫힘 → 아래에서 힘 조절 · 확인
            self.grip(DESCEND_OPEN if not self.sim else OPEN)  # 들지 말고 바닥에서 바로 벌림
            if not again:
                self.fail_reason = f"모서리에 걸림 (닫힘 {stuck:.0f}% > {GRASP_MAX:.0f}%)"
                self.reach((x, y, z + ABOVE), SLOW, "위로 비킴")
                self.log(f"  ✗ 못 잡음: {self.fail_reason}")
                return False
            self.reach((x, y, z + 0.02), SLOW, "손가락이 물체를 넘게 살짝 위로", allow_block=True)
            x += REGRASP_DX  # 팔 앞쪽 = 움직이는 손가락 쪽 (손목 카메라 화면 위)
            self.reach((x, y, z + 0.02), SLOW, f"앞으로 {REGRASP_DX * 100:.1f}cm 옮김")
            self.reach((x, y, z), SLOW, "다시 물체 높이", allow_block=True)
            self.grip(CLOSE)
        self._ease_grip()  # 단단한 물체면 '꽉 짜기' 를 풀어 모터 과부하 꺼짐 막기
        if getattr(self, "on_closed", None):  # 닫은 순간 (들기 전) 사진 등 — 어디를 쥐었는지 보기용
            self.on_closed()
        self.holding, pct = self._holding("닫은 뒤")
        if self.sim:  # 가짜 팔: 가상 세계가 잡혔는지 정함
            self.holding = self.sim.grasp(xyz)
            pct = 30.0 if self.holding else 0.0
        if not self.holding:
            self.fail_reason = f"닫았는데 빈손 (그리퍼 {pct:.0f}%)"
        # 들고 있으면 무게로 팔이 5° 넘게 처져 '막힘' 으로 멈추곤 함 (2026-12-07 리모컨, 남은 차이 5.5°)
        # → 들어 올리기는 처져서 멈춰도 오류로 보지 않고 다음으로 (잡았는지는 아래에서 다시 확인)
        self.reach((x, y, z + ABOVE), SLOW, "들어 올림", allow_block=True)
        if (
            self.holding and not self.sim
        ):  # 들어 올린 뒤에도 쥐고 있나 다시 확인 (더 닫아 보기 포함)
            self._sleep(0.3)  # 빠질 거면 빠질 시간
            self.holding = self.still_holding("들어 올린 뒤")
            if not self.holding:
                self.fail_reason = "들어 올리다 놓침"
        self.log(f"  {'✓ 잡았음' if self.holding else '✗ 못 잡음'} (그리퍼 {pct:.0f}%)")
        if not self.holding:
            self.grip(OPEN)
        return self.holding

    def move_safely(self, goals, label, speed=SLOW, avoid_car=False):
        """접힌 자세 등 먼 곳에서 가르친 자세로: 관절을 한꺼번에 보내지 않고, 접기(fold)와 같은 계산으로
        '팔이 가장 덜 내려가는 순서' 로 나눠 천천히 (GPT 리뷰 2026-12-08: 동시에 움직이면 차 · 바닥에 닿을 수 있음)"""
        try:
            order, lowest = safest_fold_order(self.bot.positions(), goals, avoid_car=avoid_car)
        except CarZoneError as e:
            raise RobotError(f"{label}: {e} → 멈춤") from e
        floor_cm = (
            -config.ARM_BASE_HEIGHT * 100
        )  # 받침 기준 실제 바닥 높이 (차 위라 받침 아래 12cm)
        if lowest < floor_cm + 3:  # GPT 리뷰: 바닥 가까이 가는 순서밖에 없으면 움직이지 않음
            raise RobotError(
                f"{label}: 가는 길에 팔이 바닥 {lowest - floor_cm:.0f}cm 위까지 내려가요 → 멈춤. "
                f"쥐는 자세를 조금 높게 다시 가르치세요"
            )
        self.log(
            f"  {label}: {len(order)}단계로 나눠 이동 (가장 낮은 곳 {lowest:.0f}cm, 바닥 위 {lowest - floor_cm:.0f}cm)"
        )
        for i, group in enumerate(order, 1):
            g = {sid: goals[sid] for sid in group}
            self._move_sync(g, f"{label} {i}/{len(order)}", speed)

    def _move_sync(self, goals, label, speed, allow_block=False):
        """여러 관절이 '같은 순간에 도착' 하게 속도를 나눠 이동 (접기와 같은 방식).
        GPT 리뷰 2026-12-08: 같은 속도면 조금 움직이는 관절이 먼저 서서 손끝이 옆으로 휨 → 열린 손가락이 물건을 밈"""
        start = self.bot.positions()
        return self._move(
            goals,
            label,
            self._sync_speeds(goals, speed, start_positions=start),
            allow_block=allow_block,
            start_positions=start,
        )

    def pick_taught(self, above, down):
        """리더 팔로 가르친 자세로 집기 (teach-and-repeat, taught_poses.py). above · down = {관절 id: 틱}.
        좌표 계산 · 카메라 맞춤 없이 저장된 자세를 그대로 재생. 성공하면 True.
        GPT 리뷰 (2026-12-08): ① 쥐는 자세로 가다 막히면 닫지 않고 그만 (바닥 · 다른 물건일 수 있음)
        ② 첫 시험은 자동 재시도 없음 — 모서리 걸림이면 벌리고 위로 비켜 실패로 기록"""
        self.fail_reason, self.align_cm, self.obj_angle = "", None, None
        self.grip(OPEN)
        self._move_sync(above, "물체 위 (가르친 자세)", FAST)
        # 12-14 저녁: 팔 무게로 어깨 · 팔꿈치가 2~4° 덜 펴져 집게가 차 쪽으로 1.5cm 덜 감 → 한쪽 핀레이 고정 손가락이
        # 리모컨 위에 얹힘. settle_pose (taught_grab 이 넣음) 가 위 자세에서 모자란 만큼 덧보내 맞추고, 그 덧보냄을
        # 쥐는 자세에도 그대로 더해 내려감 (바닥 · 물건 근처에서는 옆으로 고치지 않음 → 물건을 밀지 않게)
        comp = {}
        if getattr(self, "settle_pose", None):
            comp = self.settle_pose(above, "물체 위") or {}
        if DESCEND_OPEN > OPEN:
            self.grip(DESCEND_OPEN)
        down_cmd = {s: down[s] + comp.get(s, 0) for s in down}
        if (
            self._move_sync(down_cmd, "쥐는 자세 (가르친 자세)", DESCEND_SPEED, allow_block=True)
            == "blocked"
        ):
            self.fail_reason = "쥐는 자세로 내려가다 막힘 (닫지 않음)"
            self._move_sync(above, "위로 비킴", SLOW)
            self.log(f"  ✗ 못 잡음: {self.fail_reason}")
            return False
        if getattr(
            self, "on_down", None
        ):  # 기록만: 실제 도착 자세 (grab_session._pose_check, 2026-12-10)
            self._sleep(0.2)
            self.on_down()
        self.grip(CLOSE)
        stuck = self._edge_caught()
        if stuck is not None:  # 모서리 · 윗면에 걸림 → 들지 않음
            self.grip(DESCEND_OPEN)
            self.fail_reason = f"모서리에 걸림 (닫힘 {stuck:.0f}% > {GRASP_MAX:.0f}%)"
            self._move_sync(above, "위로 비킴", SLOW)
            self.log(f"  ✗ 못 잡음: {self.fail_reason}")
            return False
        self._ease_grip()
        if getattr(self, "on_closed", None):
            self.on_closed()
        self.holding, pct = self._holding("닫은 뒤")
        if not self.holding:
            self.fail_reason = f"닫았는데 빈손 (그리퍼 {pct:.0f}%)"
        self._move_sync(
            above, "들어 올림", SLOW, allow_block=True
        )  # 무게로 처져 멈춰도 오류 아님 (pick_at 과 같음)
        if self.holding:
            self._sleep(0.3)
            self.holding = self.still_holding("들어 올린 뒤")
            if not self.holding:
                self.fail_reason = "들어 올리다 놓침"
        self.log(f"  {'✓ 잡았음' if self.holding else '✗ 못 잡음'} (그리퍼 {pct:.0f}%)")
        if not self.holding:
            self.grip(OPEN)
        return self.holding

    def place_at(self, xyz):
        """들고 있는 물건을 바닥 xyz(m, 팔 받침 기준, 잡을 때와 같은 높이)에 내려놓는다 (팔 서비스 place).
        반환: "" = 놓고 손을 뺌 / "out_of_reach" / "blocked" = 내려가다 무언가에 막힘
        (물건은 쥔 채 그 자리에 멈춤 — 손·발 위에서 놓거나 다시 들어 올리지 않는다)
        / "release_stuck" = 놓으려 했는데 집게가 안 벌어짐 (그 자리에 멈춤).
        stop 이 오면 Stopped: 놓지 않고 그 자리에 멈춘다 (떨어뜨리지 않게)."""
        x, y, z = xyz
        self.fail_reason = ""
        ok, why = check_reach((x, y, z + ABOVE))
        if not ok or not check_reach(xyz)[0]:
            self.fail_reason = f"닿지 않음: {why}"
            self.log(f"  ✗ 내려놓기 불가: {why}")
            return "out_of_reach"
        t0 = time.monotonic()
        # ① 놓을 자리 위로: 공중 이동이라 관절을 맞춰(같이 도착) 빠르게. 예전 FAST 200 은 약 10초 (2026-12-10 실측)
        self._move_sync(self._plan((x, y, z + ABOVE)), "놓을 자리 위", PLACE_TRANSIT)
        # ② 천천히 내리기: 손·발에 닿을 수 있어 느리게 그대로. 막히면 _move 가 그 자리에 고정
        hit = self.reach((x, y, z), SLOW, "천천히 내리기", allow_block=True)
        gap = float(arm_tip(current_urdf_deg(self.bot))[2]) - z
        self.log(f"  내린 높이: 목표보다 {gap * 100:+.1f}cm ({hit})")
        if gap > PLACE_BLOCKED:
            self.fail_reason = f"바닥보다 {gap * 100:.1f}cm 위에서 막힘"
            self.log(f"  ✗ {self.fail_reason} → 놓지 않고 멈춤")
            return "blocked"
        # ③ 놓기: 끝까지(70%) 벌리지 않고 지금 + 30%p 만 → 기다림이 짧다. grip 이 먼저 stop 을 확인
        before = self.bot.gripper_percent()
        before = 0.0 if before is None else before
        self.grip(min(OPEN, before + PLACE_OPEN_ADD), speed=PLACE_OPEN_SPEED)
        now = self.bot.gripper_percent()
        if not self.sim and (now is None or now - before < PLACE_OPEN_MIN):
            # 집게가 안 벌어짐 = 물건이 아직 끼어 있을 수 있음 → 손을 빼지 않고 그 자리에 멈춤
            self.fail_reason = (
                f"집게가 안 벌어짐 ({before:.0f}% → {now if now is None else round(now)}%)"
            )
            self.log(f"  ✗ {self.fail_reason} → 그 자리에 멈춤")
            return "release_stuck"
        self.holding = False
        self.log(f"  ✓ 내려놓음 ({time.monotonic() - t0:.1f}s)")
        # ④ 손 빼기: 처음 3cm 는 천천히(손가락이 물건을 건드리지 않게), 나머지는 조금 빠르게
        self.reach((x, y, z + PLACE_LIFT_SLOW), SLOW, "손 빼기 1")
        self._move_sync(self._plan((x, y, z + ABOVE)), "손 빼기 2", PLACE_LIFT_SPEED)
        return ""

    def _plan(self, xyz):
        """좌표 → 관절 목표 (못 닿으면 RobotError). reach 와 같은 계산, 움직이지는 않음"""
        goals = plan_reach(self.bot, xyz, self.roll_deg)
        if goals is None:
            raise RobotError(
                f"닿을 수 없는 곳 {tuple(round(v, 3) for v in xyz)}: {check_reach(xyz)[1]}"
            )
        return goals

    def carry(self):
        """물건을 든 채 몸 쪽으로 붙인 자세 (차가 움직여도 되는 자세)"""
        self.pose("carry")

    def fold(self, speed=SLOW):
        """기본 자세: 팔은 작게 접고 그리퍼(손목 카메라)는 앞을 본다.
        접는 순서는 지금 자세에서 여러 순서를 미리 계산해 보고 팔이 가장 덜 내려가는 것으로
        (예: 어깨가 앞으로 기운 채 팔꿈치부터 접으면 손끝이 5cm 더 내려감 — 2026-11-30 계산)"""
        goals = fold_goals(self.bot)
        start = self.bot.positions()
        order, lowest = safest_fold_order(start, goals)
        names = {1: "베이스", 2: "어깨", 3: "팔꿈치", 4: "손목", 5: "비틀기"}
        self.log(
            f"  접는 순서: {' → '.join('·'.join(names[s] for s in g) for g in order)}"
            f"  (가장 낮은 곳 {lowest:.0f}cm)"
        )
        for i, group in enumerate(order, 1):
            g = {sid: goals[sid] for sid in group}
            # 끝까지 접힌 자세는 팔꿈치가 몸에 닿아 10°쯤 모자라게 멈추기도 함 (2026-12-07, 두 번 연속)
            # → 막히면 그 자리에 세우고(계속 밀지 않음) 알림만, 프로그램은 멈추지 않음
            if self._move_sync(g, f"접기 {i}/{len(order)}", speed, allow_block=True) == "blocked":
                self.log(
                    "    (접기가 끝까지 안 됨 — 팔은 그 자리에 세워 둠. 차를 움직이기 전엔 확인)"
                )
        self.roll_deg = 0.0  # 접으면 손목 비틀기도 가운데로 돌아옴

    def _sync_speeds(self, goals, speed, floor=20, *, start_positions=None):
        """여러 관절을 '같은 시간에 도착' 하게 관절마다 속도를 나눔 → {관절: 속도}.
        모두 같은 속도면 조금 움직이는 관절이 먼저 끝나 길이 계산(일직선)과 달라짐.
        가장 멀리 가는 관절 = speed, 나머지는 움직일 양에 비례 (너무 느리면 덜컥거려서 최소 floor)"""
        pos = self.bot.positions() if start_positions is None else start_positions
        dist = {s: abs(g - pos[s]) for s, g in goals.items() if pos.get(s) is not None}
        far = max(dist.values(), default=0)
        if len(goals) < 2 or far == 0 or len(dist) < len(goals):
            return speed  # 한 관절뿐이거나 위치를 못 읽음 → 그대로
        return {s: max(floor, round(speed * d / far)) for s, d in dist.items()}

    def is_folded(self, tol_deg=6.0):
        """지금 접힌 자세인가 (차가 출발해도 되는가)"""
        goals, pos = fold_goals(self.bot), self.bot.positions()
        return all(
            abs(pos[s] - g) / TICKS_PER_DEG <= tol_deg for s, g in goals.items() if s in (2, 3, 4)
        )

    def look(self):
        """손목 카메라로 앞 바닥을 보는 자세"""
        self.pose("look")

    def handover(self, wait_s=20.0):
        """사람에게 건네기: 천천히 뻗고 → (기본) HANDOVER_HOLD_S 초 뒤 놓기 / ("pull") 사람이 당기면 놓기 → 몸 쪽으로.
        반환: True = 건넴, False = 시간 안에 안 가져감 (물건은 계속 들고 있음)"""
        started = time.monotonic()
        self.pose("handover", SLOW)  # 사람 쪽으로 천천히
        self._sleep(0.5)  # 흔들림이 멎을 때까지
        if HANDOVER_MODE == "time" and not self.sim:
            ready = time.monotonic()
            given = self._handover_timed(wait_s)
            self.log(
                f"  [시간] 건네기 자세 {ready - started:.2f}초 · 전체 {time.monotonic() - started:.2f}초"
            )
            return given
        base = {sid: self._load(sid) for sid in (4, 6)}  # 기준 부하 (손목 · 그리퍼)
        self.log("  🤝 받아 주세요 (물건을 살짝 당기면 놓습니다)")
        t0, pulled_since = time.time(), None
        while time.time() - t0 < wait_s:
            self._check_quit()
            pulled = (
                self.sim.pulled()
                if self.sim
                else any(abs(self._load(sid) - base[sid]) >= PULL_LOAD for sid in base)
            )
            if pulled:
                pulled_since = pulled_since or time.time()
                if time.time() - pulled_since >= PULL_HOLD:
                    self.bot.gripper(OPEN, speed=300)  # 놓기 (팔은 움직이지 않음)
                    self._sleep(0.8)
                    self.holding = False
                    self.log("  ✓ 건넸습니다")
                    self.pose("carry", SLOW)  # 사람 손에서 천천히 물러남
                    return True
            else:
                pulled_since = None
            time.sleep(0.05)
        self.log("  … 시간 안에 안 가져갔습니다 (계속 들고 있음)")
        self.pose("carry", SLOW)
        return False

    def _handover_timed(self, wait_s):
        """다 뻗은 뒤 HANDOVER_HOLD_S 초 세고 → 집게를 벌려 놓기 → 벌어졌는지 확인 → 천천히 물러남.
        멈춤(stop)이 오면 세는 도중이라도 놓지 않고 그 자리에 멈춘다 (_sleep · grip 이 확인)."""
        started = time.monotonic()
        hold = max(0.0, min(HANDOVER_HOLD_S, wait_s - 1.0))  # 서비스 시간 제한 안에서
        self.log(f"  🤝 받아 주세요 — {hold:.0f}초 뒤 놓아요")
        left = hold
        while left > 0:  # 1초마다 남은 시간 (화면 · 기록용)
            step = min(1.0, left)
            self._sleep(step)
            left -= step
            if left > 0:
                self.log(f"     {left:.0f}…")
        before = self.bot.gripper_percent()
        before = 0.0 if before is None else before
        self.grip(OPEN, speed=300)  # 놓기 (팔은 움직이지 않음)
        now = self.bot.gripper_percent()
        if not _handover_opened(before, now):
            self.log(f"  ✗ 집게가 안 벌어짐 ({before:.0f}% → {now:.0f}%) → 든 채로 물러남")
            self.pose("carry", SLOW)
            return False
        self.holding = False
        released_after = time.monotonic() - started
        if now is None:
            self.log("  ✓ 놓았습니다 (집게 위치는 못 읽음, 놓으라고는 보냄)")
        else:
            self.log(f"  ✓ 놓았습니다 (집게 {before:.0f}% → {now:.0f}%)")
        self._sleep(HANDOVER_LET_GO_S)  # 사람이 가져갈 시간
        self.pose("carry", SLOW)  # 사람 손에서 천천히 물러남
        self.log(f"  [시간] 받기 안내부터 놓기 확인까지 {released_after:.2f}초")
        return True

    def missing_poses(self):
        have = self.bot.poses()
        return [n for n in FIXED_POSES if n not in have]

    # ── 내부 ──────────────────────────────────────────────────────────────
    def _load(self, sid):
        v = self.bot.driver.get_load(sid)
        return v or 0

    def _wait_until_safe(self, label):
        if not self.is_unsafe():
            return
        self.log(f"  ⏸ 멈춤 ({label}) — 안전해질 때까지 대기")
        while self.is_unsafe():
            self._check_quit()
            time.sleep(0.1)
        self.log("  ▶ 다시 출발")

    def _sleep(self, seconds):
        """멈춤을 0.05초마다 확인하며 쉰다 (그냥 sleep 하면 그동안 stop이 늦게 먹힘, 팀 dev #219)"""
        end = time.time() + seconds
        while True:
            self._check_quit()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.05, left))

    def _check_quit(self):
        if self.should_quit():
            self.bot.stop()
            raise Stopped("비상정지")
