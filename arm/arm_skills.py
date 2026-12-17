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
GRASP_MIN = 4.0  # 닫은 뒤 이 % 보다 덜 닫혔으면 = 무언가 끼어 있음 (단단한 물체)
GRASP_LOAD = 58  # 끝까지 닫혔어도 그리퍼 모터 힘이 이보다 크면 = 말랑한 물체를 쥐고 있음. 2026-12-02 차 위 실측: 빈손 40, 스펀지 공 76~84 → 가운데
SQUEEZE = 3.0  # 단단한 물체에 막힌 뒤 '멈춘 자리보다 이만큼(%) 더 닫힌 곳' 을 목표로 = 적당히 쥐기 (실물로 조정)
FAST, SLOW = 200, 70  # 서보 속도 (틱/초). 물체 · 사람 가까이에서는 SLOW
# 물체 위 이 높이(잡는 높이 기준)에서 위치를 맞추고 내려감. 키 큰 물체는 MOBILE_ARM_ABOVE=0.10 처럼 높여야
# 손가락이 물체 윗면을 치지 않음 (2026-12-02 높이 7.5cm 막대가 6cm 에서 쓰러짐). 16 보정도 같은 값으로 할 것
ABOVE = float(os.environ.get("MOBILE_ARM_ABOVE", "0.06"))
# 위치 맞춤 뒤 내려가기 직전에 옆으로 더 옮기는 거리 (cm, 팔 왼쪽 + = 차 앞에서 볼 때 오른쪽).
# 2026-12-03 ㄴ자 주황 막대: 손가락이 기둥 왼쪽에 반쯤 걸려 아슬아슬 → 1.0 으로 5번 연속 성공
GRIP_DY = float(os.environ.get("MOBILE_ARM_GRIP_DY", "0")) / 100
ARRIVE_DEG = 2.0  # 목표와 이만큼 안이면 도착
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
ALIGN_SETTLE = 0.3  # 움직인 뒤 이 초 기다렸다 보기 (흔들린 사진은 위치가 틀림)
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
# 내려놓기: 손끝이 목표 높이보다 이만큼(m) 넘게 위에서 멈췄으면 = 바닥 말고 다른 것(손·발 등)에 막힘
# → 놓지 않는다. 잡을 때와 같은 높이로 내리니 물건 바닥은 목표 높이에서 바닥에 닿는다 (계산 오차 1cm 안)
PLACE_BLOCKED = 0.025
# 내려놓기 속도 (2026-12-10 실물: 예전 19.8초 → 이 값으로 14.4~16.0초 7번, 놓기까지 약 9초)
PLACE_TRANSIT = 450  # 놓을 자리 위로 가는 공중 이동
PLACE_OPEN_ADD = 30  # 놓을 때 지금보다 이만큼(%p)만 벌림 (끝까지 70% 는 기다림이 김)
PLACE_OPEN_SPEED = 450  # 그때 집게 속도
PLACE_OPEN_MIN = 20  # 이만큼(%p)도 안 벌어지면 물건이 끼어 있을 수 있음 → 손 빼지 않고 멈춤
PLACE_LIFT_SLOW = 0.03  # 손 빼기 처음 3cm 는 SLOW
PLACE_LIFT_SPEED = 250  # 나머지 손 빼기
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
]


def safest_fold_order(start_raw, goal_raw):
    """여러 순서를 계산으로 미리 움직여 보고, 팔이 가장 덜 내려가는 순서를 고른다"""
    from arm_ik import TICKS_PER_DEG

    to_q = lambda raw: np.array([(raw[s] - 2048) / TICKS_PER_DEG for s in range(1, 6)])  # noqa: E731
    best = None
    for order in FOLD_ORDERS:
        q, worst = to_q(start_raw), 99.0
        for group in order:
            tgt = q.copy()
            for s in group:
                tgt[s - 1] = (goal_raw[s] - 2048) / TICKS_PER_DEG
            for t in np.linspace(0, 1, 20):
                worst = min(worst, _lowest_cm(q + (tgt - q) * t))
            q = tgt
        if best is None or worst > best[1] + 0.3:  # 0.3cm 넘게 나을 때만 바꿈 (앞 후보 우선)
            best = (order, worst)
    return best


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

    # ── 기본: 목표까지 안전하게 이동 ───────────────────────────────────────
    def _move(self, goals, label, speed=FAST, timeout=None):
        """서보 목표 {id: 값} 로 이동. 도중에 위험하면 멈췄다가 안전해지면 다시 출발"""

        def send():
            self._check_quit()  # 멈춤 뒤에 새 목표를 보내지 않게 (보내기 전에 먼저 확인, #219)
            self.bot._move_positions(dict(goals), speed)

        if timeout is None:  # 움직일 양 ÷ 속도 + 여유 (먼 길도 끝까지 기다림)
            pos = self.bot.positions()
            far = max(
                (abs(g - pos[s]) for s, g in goals.items() if pos.get(s) is not None), default=0
            )
            timeout = 8.0 + (far / speed * 1.5 if speed else 0)
        self._wait_until_safe(label)
        send()
        goals = dict(self.bot._goals)  # 범위 안으로 잘린 실제 목표
        deadline, still_since, prev = time.time() + timeout, None, None
        lost_since = None
        while True:
            self._check_quit()
            if self.is_unsafe():
                self.bot.stop()
                self._wait_until_safe(label)
                send()
                deadline, still_since, prev = time.time() + timeout, None, None
                continue
            pos = self.bot.positions()
            err = known_error_deg(goals, pos)
            if err is None:  # 하나도 못 읽음: 잠깐이면 다시 읽고, 이어지면 멈추고 알린다
                lost_since = lost_since or time.time()
                if time.time() - lost_since > READ_LOST_S:
                    self.bot.stop()
                    raise RobotError(READ_LOST_MSG)
                time.sleep(0.05)
                continue
            lost_since = None
            if err <= ARRIVE_DEG:
                break
            if prev and all(
                pos.get(s) is not None and prev.get(s) is not None and abs(pos[s] - prev[s]) <= 2
                for s in goals
            ):
                still_since = still_since or time.time()
                if time.time() - still_since > 0.7:  # 막혀서 안 움직임 (물체 · 바닥 등)
                    break
            else:
                still_since = None
            prev = pos
            if time.time() > deadline:
                self.log(f"  ⚠ {label}: 시간 초과 (남은 차이 {err:.1f}°)")
                break
            time.sleep(0.05)
        self.log(f"  → {label}")

    def pose(self, name, speed=FAST):
        """가르쳐 둔 고정 자세로 (그리퍼는 그대로)"""
        entry = self.bot.poses().get(name)
        if entry is None:
            raise RobotError(f"자세 '{name}' 이 없습니다 → scripts/04_teach_poses.py 로 가르치기")
        goals = {sid: self.bot.driver.get_position(sid) for sid in range(1, 6)}  # 기본 = 지금 자리
        from soarm.robot import POSE_FORMAT, _decode

        raw = _decode(entry.get("positions"), entry.get("format") == POSE_FORMAT)
        goals.update({sid: v for sid, v in raw.items() if sid != 6})
        self._move(goals, name, speed)

    def reach(self, xyz, speed=FAST, label=None):
        """손끝을 좌표 xyz (m) 로. 닿지 않으면 RobotError"""
        goals = plan_reach(self.bot, xyz)
        if goals is None:
            raise RobotError(
                f"닿을 수 없는 곳 {tuple(round(v, 3) for v in xyz)}: {check_reach(xyz)[1]}"
            )
        self._move(
            goals, label or f"({xyz[0] * 100:.0f}, {xyz[1] * 100:.0f}, {xyz[2] * 100:.0f})cm", speed
        )

    def grip(self, percent, speed=300):
        self._check_quit()
        self._wait_until_safe("그리퍼")
        self.bot.gripper(percent, speed=speed)
        # 최대 4초 기다린다. 그 사이 stop이 오면 bot.stop()이 목표를 비워서 기다리기가 바로 끝나고
        # (팔 서비스는 stop을 받자마자 bot.stop()을 부른다, #219), 아래 확인에서 그만둔다.
        # 0.2초씩 나눠 기다리면 '막혀서 0.5초 안 움직임 = 도착'을 못 봐서 늘 4초를 다 쓴다
        self.bot.wait_until_settled(timeout=4)
        self._check_quit()
        self._sleep(0.2)

    def _ease_grip(self):
        """단단한 물체에 막혀 멈췄으면 목표를 '멈춘 자리 - SQUEEZE %' 로 바꿔 적당한 힘으로 쥔다.
        2026-12-02: 목표 0% 인 채 11% 에서 막혀 힘 500(최대)으로 계속 밀다가 그리퍼 모터가
        과부하 보호로 스스로 토크를 꺼서 들어 올리는 중에 물체를 놓침"""
        if self.sim:
            return
        pct = self.bot.gripper_percent()
        if pct is None or pct <= GRASP_MIN:  # 끝까지 닫힘 = 빈손이거나 말랑한 물체 → 그대로
            return
        self._check_quit()
        self.bot.gripper(max(pct - SQUEEZE, 0.0), speed=300)
        self._sleep(0.4)  # 힘이 줄어들 시간
        self.log(
            f"  그리퍼 {pct:.0f}% 에서 막힘 → 목표 {max(pct - SQUEEZE, 0):.0f}% 로 (힘 {self.bot.gripper_load()})"
        )

    def _holding(self, when=""):
        """그리퍼에 무언가 있나: ① 덜 닫힘(단단한 물체) 또는 ② 끝까지 닫혔어도 모터가 세게 누르는 중(말랑한 물체).
        반환: (잡았나, 그리퍼 %). 2026-12-01 스펀지 공을 들고도 1% 까지 닫혀 '빈손' 으로 놓아 버린 일 때문"""
        pct = self.bot.gripper_percent() or 0.0
        load = getattr(self.bot, "gripper_load", lambda: None)()  # 가짜 팔 등 못 읽으면 None
        held = pct > GRASP_MIN or (load is not None and load > GRASP_LOAD)
        self.log(
            f"  그리퍼 {when}: {pct:.0f}% 닫힘 정도, 모터 힘 {load if load is not None else '?'} "
            f"(기준 {GRASP_LOAD}) → {'잡음' if held else '빈손'}"
        )
        return held, pct

    # ── 기술 ─────────────────────────────────────────────────────────────
    def align(self, x, y, z, names):
        """손목 카메라로 물체가 집게 정중앙 아래에 오게 고친다 (물체 위 ABOVE 높이에서).
        반환: 고친 (x, y) / None = 손목 카메라에 물체가 안 보임 (위치가 크게 틀림 → 집지 않음)"""
        x0, y0 = x, y
        for i in range(1, ALIGN_TRIES + 1):
            self._sleep(ALIGN_SETTLE)  # 팔 흔들림이 멎은 뒤의 새 사진으로
            move = self.aligner.step(names, math.atan2(y, x))
            if move is None:
                self.log("  ✗ 손목 카메라에 물체가 안 보임")
                self.fail_reason = f"카메라에 안 보임 ({i}번째 사진)"
                return None
            if move == (0.0, 0.0):
                self.align_cm = round(math.hypot(x - x0, y - y0) * 100, 1)
                self.log(f"  ✓ 위치 맞춤 끝 (처음 위치에서 {self.align_cm:.1f}cm 고침)")
                return x, y
            x, y = x + move[0], y + move[1]
            self.align_cm = round(math.hypot(x - x0, y - y0) * 100, 1)
            if self.align_cm > ALIGN_MAX * 100:  # 너무 많이 고쳐야 함 = 다른 것을 보고 있음
                self.log(f"  ✗ 위치 차이가 {ALIGN_MAX * 100:.0f}cm 넘음 → 집지 않음")
                self.fail_reason = (
                    f"위치 차이 {self.align_cm:.1f}cm > {ALIGN_MAX * 100:.0f}cm ({i}번째)"
                )
                return None
            self.reach(
                (x, y, z + ABOVE),
                SLOW,
                f"위치 맞춤 {i} ({move[0] * 100:+.1f}, {move[1] * 100:+.1f})cm",
            )
        self.log("  ~ 위치 맞춤 횟수 끝 (마지막 위치로 집기)")
        return x, y

    def pick_at(self, xyz, names=None):
        """물체 위치 xyz 에서 집기. 성공하면 True (실제로 무언가 잡혔는지 그리퍼로 확인).
        names 를 주고 손목 카메라 보정이 되어 있으면, 내려가기 전에 손목 카메라로 위치를 맞춘다"""
        x, y, z = xyz
        self.fail_reason, self.align_cm = "", None  # 이번 시도 기록 새로
        ok, why = check_reach((x, y, z + ABOVE))
        if not ok:
            self.log(f"  ✗ 집기 불가: {why}")
            self.fail_reason = f"닿지 않음: {why}"
            return False
        self.grip(OPEN)
        self.reach((x, y, z + ABOVE), FAST, "물체 위")
        if names and self.aligner is not None and self.aligner.ready:
            fixed = self.align(x, y, z, names)
            if fixed is None:
                return False
            x, y = fixed
            if GRIP_DY:  # 옆으로 조금 옮겨 손가락이 기둥 가운데를 쥐게
                y += GRIP_DY
                self.reach((x, y, z + ABOVE), SLOW, f"옆으로 {GRIP_DY * 100:+.1f}cm")
            xyz = (x, y, z)
        self.reach((x, y, z), SLOW, "물체 높이")
        self.grip(CLOSE)
        self._ease_grip()  # 단단한 물체면 '꽉 짜기' 를 풀어 모터 과부하 꺼짐 막기
        self.holding, pct = self._holding("닫은 뒤")
        if self.sim:  # 가짜 팔: 가상 세계가 잡혔는지 정함
            self.holding = self.sim.grasp(xyz)
            pct = 30.0 if self.holding else 0.0
        if not self.holding:
            self.fail_reason = f"닫았는데 빈손 (그리퍼 {pct:.0f}%)"
        self.reach((x, y, z + ABOVE), SLOW, "들어 올림")
        if self.holding and not self.sim:  # 들어 올린 뒤에도 쥐고 있나 다시 확인
            self.holding, _ = self._holding("들어 올린 뒤")
            if not self.holding:
                self.fail_reason = "들어 올리다 놓침"
        self.log(f"  {'✓ 잡았음' if self.holding else '✗ 못 잡음'} (그리퍼 {pct:.0f}%)")
        if not self.holding:
            self.grip(OPEN)
        return self.holding

    def place_at(self, xyz):
        """들고 있는 물건을 바닥 xyz(m, 팔 받침 기준, 잡을 때와 같은 높이)에 내려놓는다.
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
        # ① 놓을 자리 위로: 공중 이동이라 빠르게 (FAST 200 은 약 10초 걸림, 2026-12-10 실측)
        self.reach((x, y, z + ABOVE), PLACE_TRANSIT, "놓을 자리 위")
        # ② 천천히 내리기: 손·발에 닿을 수 있어 느리게
        self.reach((x, y, z), SLOW, "천천히 내리기")
        gap = float(arm_tip(current_urdf_deg(self.bot))[2]) - z
        self.log(f"  내린 높이: 목표보다 {gap * 100:+.1f}cm")
        if gap > PLACE_BLOCKED:
            self.bot.stop()  # 막힌 자리에서 더 누르지 않게 목표 = 지금 위치
            self.fail_reason = f"바닥보다 {gap * 100:.1f}cm 위에서 막힘"
            self.log(f"  ✗ {self.fail_reason} → 놓지 않고 멈춤")
            return "blocked"
        # ③ 놓기: 끝까지 벌리지 않고 지금 + PLACE_OPEN_ADD %p 만 (기다림이 짧다). grip 이 먼저 stop 확인
        before = self.bot.gripper_percent()
        before = 0.0 if before is None else before
        self.grip(min(OPEN, before + PLACE_OPEN_ADD), speed=PLACE_OPEN_SPEED)
        now = self.bot.gripper_percent()
        if not self.sim and (now is None or now - before < PLACE_OPEN_MIN):
            # 집게가 안 벌어짐 = 물건이 아직 끼어 있을 수 있음 → 손을 빼지 않고 그 자리에 멈춤
            self.fail_reason = f"집게가 안 벌어짐 ({before:.0f}% → {now}%)"
            self.log(f"  ✗ {self.fail_reason} → 그 자리에 멈춤")
            return "release_stuck"
        self.holding = False
        self.log(f"  ✓ 내려놓음 ({time.monotonic() - t0:.1f}s)")
        # ④ 손 빼기: 처음 3cm 는 천천히 (손가락이 물건을 건드리지 않게), 나머지는 조금 빠르게
        self.reach((x, y, z + PLACE_LIFT_SLOW), SLOW, "손 빼기 1")
        self.reach((x, y, z + ABOVE), PLACE_LIFT_SPEED, "손 빼기 2")
        return ""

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
            self._move({sid: goals[sid] for sid in group}, f"접기 {i}/{len(order)}", speed)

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
        """사람에게 건네기: 천천히 뻗고 → (기본 "time") HANDOVER_HOLD_S 초 뒤 놓기
        / ("pull" · 가상 세계) 사람이 당기면(부하 변화) 놓기 → 몸 쪽으로.
        반환: True = 건넴, False = 안 놓음 (시간 안에 안 가져감 · 집게가 안 벌어짐, 물건은 계속 들고 있음)"""
        self.pose("handover", SLOW)  # 사람 쪽으로 천천히
        self._sleep(0.5)  # 흔들림이 멎을 때까지
        if HANDOVER_MODE == "time" and not self.sim:
            return self._handover_timed(wait_s)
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
        self.grip(OPEN)  # 놓기 (팔은 움직이지 않음)
        now = self.bot.gripper_percent()
        if not _handover_opened(before, now):
            self.log(f"  ✗ 집게가 안 벌어짐 ({before:.0f}% → {now:.0f}%) → 든 채로 물러남")
            self.pose("carry", SLOW)
            return False
        self.holding = False
        if now is None:
            self.log("  ✓ 놓았습니다 (집게 위치는 못 읽음, 놓으라고는 보냄)")
        else:
            self.log(f"  ✓ 놓았습니다 (집게 {before:.0f}% → {now:.0f}%)")
        self._sleep(HANDOVER_LET_GO_S)  # 사람이 가져갈 시간
        self.pose("carry", SLOW)  # 사람 손에서 천천히 물러남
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
        """멈춤을 0.05초마다 확인하며 쉰다 (그냥 sleep 하면 그동안 stop이 늦게 먹힘, #219)"""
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
