"""좌표 → 관절 (역기구학). "손끝을 로봇 받침 기준 (x, y, z) 에 보내려면 모터를 몇으로?"

좌표 기준 (m): x = 팔 앞쪽, y = 팔 왼쪽, z = 위쪽, 0 = '팔이 도는 중심' 아래, 받침 바닥 높이
설계도(URDF)의 0점과는 앞뒤로 config.ARM_X_CORRECTION 만큼 다르다 → to_model() · arm_tip() 이 바꿔 줌.
so101-lab/my/follow_red_ball.py 의 검증된 계산을 옮겨 왔다.

    from arm_ik import plan_reach
    goals = plan_reach(bot, (0.22, 0.03, 0.05))   # {1: 서보값, ..., 5: 서보값} 또는 None(닿지 않음)
"""

import math

import numpy as np

import config
from soarm.driver_sdk import JOINT_LIMITS, POS_CENTER, position_from_fraction
from soarm.kinematics import LIMITS_DEG, fk, frames, ik_numeric

REACH_MIN, REACH_MAX = 0.12, 0.33  # 받침에서 이보다 가깝거나 멀면 거부 (팔 길이 · 넘어짐 방지)
Z_MIN = -config.ARM_BASE_HEIGHT + 0.01  # 바닥보다 1cm 위까지만 (차 위에 있으니 바닥은 받침 아래)
Z_MAX = 0.30  # 너무 높으면 거부
SEEDS = [
    np.zeros(5),
    np.array([0, -30, 30, 60, 0.0]),
    np.array([0, 20, -20, 60, 0.0]),
]  # 예비 시작 자세
DOWN_WEIGHT = 0.05  # '집게 아래로' 를 얼마나 중요하게 볼지


# 각도 ↔ 서보값 방식 (config.ANGLE_MODEL)
#   "center": 서보 2048 = 설계도 0° (PPT 방식). 모터 EEPROM 에 가운데 기준(homing offset)이
#             저장된 '정식 보정된 팔' 에 맞다. 이 팔은 6개 모두 저장돼 있음 (2026-11-30 확인)
#   "window": 잰 범위 양끝을 설계도 범위 양끝에 늘려 맞춤 (예전 팀 코드 방식, 몇 도씩 어긋날 수 있음)
# 서보 한 바퀴 = 4096 칸 (0~4095). 4095 로 나누면 각도가 조금씩 어긋난다 (#219)
TICKS_PER_DEG = 4096 / 360


def to_model(xyz):
    """우리 좌표(팔이 도는 중심 기준) → 설계도 좌표 (계산할 때만 씀)"""
    x, y, z = xyz
    return np.array([x + config.ARM_X_CORRECTION, y, z], float)


def arm_tip(q_deg):
    """관절 각도 → 손끝 위치 (우리 좌표, m). 화면 출력 · 가상 세계는 이것을 쓴다"""
    p = np.array(fk(q_deg), float)
    p[0] -= config.ARM_X_CORRECTION
    return p


def urdf_deg_to_raw(sid, deg):
    """설계도(URDF) 각도(도) → 모터 서보값(0~4095). 범위 밖은 이동할 때 SDK 가 잘라낸다"""
    lim = JOINT_LIMITS.get(sid) or {}
    if lim.get("invert"):
        deg = -deg
    if config.ANGLE_MODEL == "center":
        return int(round(POS_CENTER + deg * TICKS_PER_DEG))
    rad = math.radians(deg)
    if "rad_min" in lim and "rad_max" in lim:
        t = (rad - lim["rad_min"]) / (lim["rad_max"] - lim["rad_min"])
        return position_from_fraction(t, lim)
    return int(round(POS_CENTER + math.degrees(rad) * TICKS_PER_DEG))


def current_urdf_deg(bot):
    """지금 관절 각도 5개 (URDF 기준, 도) — 계산 시작점"""
    if config.ANGLE_MODEL == "center":
        pos = bot.positions()
        q = [(pos[s] - POS_CENTER) / TICKS_PER_DEG for s in range(1, 6)]
        return np.array(
            [
                -v if (JOINT_LIMITS.get(s) or {}).get("invert") else v
                for s, v in zip(range(1, 6), q, strict=False)
            ]
        )
    rad = bot.joint_radians()
    return np.degrees([rad[i] for i in range(1, 6)])


def tilt(q, target=None):
    """집게가 바로 아래에서 앞뒤로 기운 각도 (rad). 0 = 똑바로 아래"""
    a = frames(q)[-1][1][:3, 2]
    xy = np.asarray(target if target is not None else fk(q), float)[:2]
    out = xy / (np.linalg.norm(xy) or 1.0)
    return float(np.arctan2(a[:2] @ out, -a[2]))


def _ik_down(target, q0, iters=150):
    """손끝 위치 + 집게가 아래를 보게. 아래를 못 보는 곳이면 위치를 지키며 최대한 아래로"""
    target = np.asarray(target, float)
    q = np.asarray(q0, float).copy()

    def resid(qq):
        return np.r_[fk(qq) - target, DOWN_WEIGHT * tilt(qq, target)]

    for _ in range(iters):
        r = resid(q)
        if np.linalg.norm(r) < 3e-4:
            break
        J = np.zeros((4, 4))
        for i in range(4):
            dq = q.copy()
            dq[i] += 0.05
            J[:, i] = (resid(dq) - r) / np.radians(0.05)
        step = J.T @ np.linalg.solve(J @ J.T + 1e-4 * np.eye(4), -r)
        before = q.copy()
        q[:4] += np.degrees(step)
        q = np.clip(q, LIMITS_DEG[:, 0], LIMITS_DEG[:, 1])
        if np.abs(q - before).max() < 0.01:
            break
    sol = ik_numeric(target, q0=q)
    return None if sol is None else sol[0]


def solve_ik(target, q):
    """목표 → 관절 각도(도). 여러 시작 자세에서 풀어 가장 아래를 보는 것을 고른다"""
    best = None
    for q0 in [q, *SEEDS]:
        sol = _ik_down(target, q0)
        if sol is not None and (best is None or abs(tilt(sol)) < abs(tilt(best)) - 0.01):
            best = sol
        if best is not None and abs(tilt(best)) < 0.02:
            break
    return best


def check_reach(xyz):
    """닿을 수 있는 구역인가 → (가능 여부, 이유)"""
    x, y, z = xyz
    r = math.hypot(x, y)
    if x < 0.05:
        return False, f"팔 뒤쪽/옆쪽 (x={x * 100:.0f}cm)"
    if not REACH_MIN <= r <= REACH_MAX:
        return False, f"거리 {r * 100:.0f}cm (가능 {REACH_MIN * 100:.0f}~{REACH_MAX * 100:.0f}cm)"
    if not Z_MIN <= z <= Z_MAX:
        return False, f"높이 {z * 100:.0f}cm (가능 {Z_MIN * 100:.0f}~{Z_MAX * 100:.0f}cm)"
    return True, "가능"


def plan_reach(bot, xyz, wrist_roll_deg=0.0):
    """손끝을 xyz 로 보내는 서보 목표 {1..5: 서보값}. 닿지 않으면 None"""
    ok, _ = check_reach(xyz)
    if not ok:
        return None
    target = to_model(xyz)  # 설계도 좌표로 바꿔서 계산
    q = solve_ik(target, current_urdf_deg(bot))
    if q is None:
        return None
    err = float(np.linalg.norm(fk(q) - target))
    if err > 0.01:  # 1cm 넘게 틀리면 쓰지 않음
        return None
    q[4] = wrist_roll_deg  # 손목 비틀기는 따로 정함 (케이블 보호: 가운데 근처)
    return {sid: urdf_deg_to_raw(sid, q[sid - 1]) for sid in range(1, 6)}
