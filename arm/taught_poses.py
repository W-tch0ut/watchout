"""리더 팔로 가르친 '집기 자세' 저장 · 불러오기 (teach-and-repeat).

47_teach_grab_ui.py (가르치기, LeRobot) 가 저장하고 → 46_grab_ui.py (집기 시험, 우리 드라이버) 가 재생한다.

    data/grab_poses/지금_집게.txt                  지금 달린 집게 이름 (없으면 '기본집게')
    data/grab_poses/<집게>/<물건>.json             {"spots": {"정면24": {"above": {...}, "down": {...}}}}

- above = 물체 위에서 기다리는 자세,  down = 내려가서 물건을 감싸는 자세 (아직 안 닫음)
- 값은 모터 원시값(0~4095 틱) — 관절 1~5 만. 집게(6번) 벌림 · 닫힘은 물건 설정(grab_presets)이 정한다.
- 집게를 바꾸면 '지금_집게.txt' 이름만 바꾸고 down 을 다시 가르친다. 예전 집게 자세는 그 폴더에 그대로 남는다.
"""

import json
import math
import re
from datetime import datetime
from pathlib import Path

DIR = Path(__file__).resolve().parent / "data" / "grab_poses"
GRIPPER_FILE = DIR / "지금_집게.txt"
DEFAULT_GRIPPER = "기본집게"
KINDS = {"above": "물체 위 자세", "down": "쥐는 자세"}
ARM_IDS = (1, 2, 3, 4, 5)  # 1 어깨좌우 · 2 어깨위아래 · 3 팔꿈치 · 4 손목위아래 · 5 손목비틀기
FORMAT = "raw_ticks"  # 모터 원시값 (LeRobot normalize=False 와 우리 드라이버가 같이 읽는 값)
_NAME_OK = re.compile(
    r"^[0-9A-Za-z가-힣_\-]{1,30}$"
)  # 폴더 · 파일 이름으로 쓰니 '/' '..' 같은 글자는 막음


class PoseError(RuntimeError):
    pass


def check_name(name, what="이름"):
    name = (name or "").strip()
    if not _NAME_OK.match(name):
        raise PoseError(f"{what} '{name}' 은 쓸 수 없어요. 한글 · 영어 · 숫자 · _ · - 로 30자 이내")
    return name


def current_gripper():
    try:
        name = GRIPPER_FILE.read_text(encoding="utf-8").strip()
        return check_name(name, "집게 이름")
    except (OSError, PoseError):
        return DEFAULT_GRIPPER


def set_gripper(name):
    name = check_name(name, "집게 이름")
    DIR.mkdir(parents=True, exist_ok=True)
    GRIPPER_FILE.write_text(name, encoding="utf-8")
    return name


def _file(obj, gripper=None):
    return (
        DIR
        / check_name(gripper or current_gripper(), "집게 이름")
        / f"{check_name(obj, '물건 이름')}.json"
    )


def load(obj, gripper=None):
    """{자리: {"above": {id: 틱}, "down": {...}, ...}} — 없으면 빈 dict"""
    f = _file(obj, gripper)
    if not f.exists():
        return {}
    data = json.loads(f.read_text(encoding="utf-8"))
    return data.get("spots", {})


def save(obj, spot, kind, raw, arm=""):
    """자세 하나 저장. raw = {관절 id(1~5): 틱}. 돌려주는 값 = 저장한 파일"""
    if kind not in KINDS:
        raise PoseError(f"자세 종류 '{kind}' 를 몰라요 ({list(KINDS)})")
    spot = check_name(spot, "자리 이름")
    clean = _validate(raw, f"{spot}/{kind}")
    f = _file(obj)
    data = (
        json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"format": FORMAT, "spots": {}}
    )
    data.update({"format": FORMAT, "gripper": current_gripper(), "object": obj})
    entry = data["spots"].setdefault(spot, {})
    entry[kind] = {str(k): v for k, v in clean.items()}
    entry[f"{kind}_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if arm:
        entry["arm"] = arm  # 어느 팔로 가르쳤나 (모터 일련번호 등, 기록용)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")  # 반쯤 쓰다 꺼져도 원래 파일이 깨지지 않게
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(f)
    return f


def get(obj, spot, kind, gripper=None):
    """재생용: {관절 id: 틱}. 없거나 이상하면 PoseError (그때는 팔을 움직이지 않는다)"""
    g = gripper or current_gripper()
    entry = load(obj, g).get(spot, {})
    if kind not in entry:
        raise PoseError(
            f"'{g}' 집게로 '{obj}' · 자리 '{spot}' 의 {KINDS.get(kind, kind)} 를 아직 안 가르쳤어요 "
            f"→ 바탕화면 '자세 가르치기' 로 먼저 저장하세요"
        )
    return _validate({int(k): v for k, v in entry[kind].items()}, f"{spot}/{kind}")


# ── 물체 위 자세 자동 계산 (2026-12-08: 사람이 '똑바로 위' 로 들기가 어려워 4번 다 3cm · 10° 쯤 어긋남) ──
LIFT_M = 0.06  # 쥐는 자세에서 집게 끝을 이만큼 바로 위로
TILT_MAX = 15  # 그러려고 집게 기울기를 최대 이만큼(도)까지 바꿔도 됨


def raw_to_deg(raw):
    """모터 틱 {1~5} → 설계도 각도 5개 (도). arm_ik 와 같은 'center' 방식"""
    import numpy as np

    import config
    from arm_ik import TICKS_PER_DEG
    from soarm.driver_sdk import JOINT_LIMITS, POS_CENTER

    if config.ANGLE_MODEL != "center":
        raise PoseError("자동 계산은 ANGLE_MODEL=center 에서만 돼요")
    q = [(raw[s] - POS_CENTER) / TICKS_PER_DEG for s in ARM_IDS]
    return np.array(
        [
            -v if (JOINT_LIMITS.get(s) or {}).get("invert") else v
            for s, v in zip(ARM_IDS, q, strict=False)
        ]
    )


def auto_above(down, lift=LIFT_M):
    """쥐는 자세 → 집게 끝을 lift(m) 만큼 '바로 위' 로 올린 자세 {관절: 틱}.
    1번(팔 좌우) · 5번(손목 비틀기)은 쥐는 자세와 똑같이 → 옆으로 어긋나거나 돌아가지 않음.
    2 · 3 · 4번(어깨 · 팔꿈치 · 손목 위아래)만 계산, 집게 기울기도 쥐는 자세와 같게."""
    import numpy as np

    from arm_ik import tilt, urdf_deg_to_raw
    from soarm.kinematics import fk

    q0 = raw_to_deg(down)
    p0, t0 = np.array(fk(q0)), tilt(q0)
    target = p0 + np.array([0, 0, lift])

    def resid(q, want):  # 손끝 위치 차이(m) + 기울기 차이(rad × 0.1)
        return np.r_[np.array(fk(q)) - target, 0.1 * (tilt(q) - want)]

    def refine(q, want):  # 조금씩 고쳐 가며 맞추기 (감쇠 가우스-뉴턴)
        q = q.copy()
        for _ in range(300):
            r = resid(q, want)
            if np.linalg.norm(r) < 2e-4:
                break
            J = np.zeros((4, 3))
            for k, i in enumerate((1, 2, 3)):  # 관절 2 · 3 · 4 만
                dq = q.copy()
                dq[i] += 0.05
                J[:, k] = (resid(dq, want) - r) / np.radians(0.05)
            # 감쇠 최소제곱: 팔이 거의 뻗은 자세에선 보통 계산이 수천 도씩 튐(2026-12-08) → 조금씩만
            step = np.degrees(np.linalg.solve(J.T @ J + 1e-4 * np.eye(3), J.T @ -r))
            # 설계도(URDF) 한계로 자르지 않음: 실제 팔은 손목을 106° 넘게 굽힘 (설계도는 95°, 2026-12-08 실측).
            # 진짜 가동범위 검사는 아래 _validate (data/calibration.json) 가 한다
            q[1:4] = q[1:4] + np.clip(step, -3, 3)
        return q

    # 팔을 거의 다 뻗은 쥐는 자세(2026-12-08: 손끝 29cm)에서 바로 출발하면 계산이 막힘 → 여러 출발점에서 찾고
    # 맞는 것 중 '쥐는 자세와 관절 차이가 가장 작은 것' (내려가는 길이 짧고 곧게)
    seeds = [q0] + [
        np.r_[q0[0], a, b, c, q0[4]]
        for a in range(20, 100, 15)
        for b in range(-100, 0, 15)
        for c in range(40, 130, 15)
    ]
    last = "계산이 맞지 않음"
    # 집게 기울기는 쥐는 자세와 같게가 먼저. 손목이 이미 한계 근처면(2026-12-08: 106°, 한계 107°) 같은 기울기로는
    # 못 올라감 → 기울기를 3° 씩 바꿔 가며 (최대 TILT_MAX) 가능한 것 중 가장 덜 바뀐 것. 손끝은 언제나 '바로 위'
    for dt in [0] + [s * d for d in range(3, TILT_MAX + 1, 3) for s in (1, -1)]:
        want = t0 + np.radians(dt)
        found = []
        for s in sorted(seeds, key=lambda s: np.linalg.norm(resid(s, want)))[
            :8
        ]:  # 가까운 출발점 8개만 다듬기 (25개면 10초)
            q = refine(s, want)
            err_mm = np.linalg.norm(np.array(fk(q)) - target) * 1000
            if err_mm > 5 or abs(np.degrees(tilt(q) - want)) > 2:
                continue
            out = {
                sid: (int(down[sid]) if sid in (1, 5) else urdf_deg_to_raw(sid, q[sid - 1]))
                for sid in ARM_IDS
            }
            try:
                out = _validate(out, f"자동 물체 위 (+{lift * 100:.0f}cm)")
            except PoseError as e:  # 실제 팔 가동범위 밖 → 다른 답
                last = str(e)
                continue
            found.append((np.abs(q - q0).max(), out))
        if found:  # 맞는 것 중 쥐는 자세와 관절 차이가 가장 작은 것 (내려가는 길이 짧게)
            return min(found, key=lambda f: f[0])[1]
    raise PoseError(
        f"쥐는 자세에서 {'위' if lift > 0 else '아래'}로 {abs(lift) * 100:.1f}cm 자세를 못 찾았어요 ({last}). 팔을 너무 뻗은 자리일 수 있어요 "
        f"→ 물건을 조금 가깝게 놓고 쥐는 자세를 다시 가르치세요"
    )


# ── 가르친 쥐는 자세를 옆으로 옮기기 (2026-12-10, 5자리 집기 시험 · 나중엔 깊이 카메라 좌표) ──
SHIFT_POS_MM = 3.0  # 손끝 위치는 이 안으로 맞아야 함
SHIFT_ROT_DEG = 4.0  # 집게 방향(바닥에서 본 방향 + 기울기)은 이 안으로 같아야 함


def _rot_err(R0, R):
    """두 방향(3×3)의 차이를 작은 회전 벡터로 (rad). 몇십 도 안쪽에서 충분히 정확"""
    import numpy as np

    E = R0.T @ R
    return 0.5 * np.array([E[2, 1] - E[1, 2], E[0, 2] - E[2, 0], E[1, 0] - E[0, 1]])


def shift_down(down, fwd_cm, left_cm, up_cm=0.0):
    """쥐는 자세 {관절: 틱} → 손끝을 앞 fwd_cm · 왼쪽 left_cm 만큼 '평행이동' 한 자세.
    손끝 높이와 집게 방향(기울기 + 바닥에서 본 방향)은 가르친 자세와 같게 → 베이스가 돌면 손목 비틀기가 반대로 돌아
    물건을 같은 방향으로 쥠 (리모컨은 5° 돌아가도 밀림, 2026-12-09). 관절 1~5 모두 계산. 못 찾으면 PoseError."""
    # up_cm: 위로도 같이 (12-10: 손목 카메라로 잴 때 집게 방향 = 카메라 방향을 바꾸지 않고 올리기)
    if not fwd_cm and not left_cm and not up_cm:
        return dict(down)
    import numpy as np

    from arm_ik import urdf_deg_to_raw
    from soarm.kinematics import frames

    q0 = raw_to_deg(down).astype(float)
    T0 = frames(q0)[-1][1]
    target, R0 = T0[:3, 3] + np.array([fwd_cm, left_cm, up_cm]) / 100, T0[:3, :3]

    def resid(q):  # 손끝 위치 차이(m) + 방향 차이(rad × 0.1 → 1° ≈ 1.7mm)
        T = frames(q)[-1][1]
        return np.r_[T[:3, 3] - target, 0.1 * _rot_err(R0, T[:3, :3])]

    def refine(q):  # auto_above 와 같은 감쇠 가우스-뉴턴, 관절 5개 모두
        q = q.copy()
        for _ in range(300):
            r = resid(q)
            if np.linalg.norm(r) < 2e-4:
                break
            J = np.zeros((6, 5))
            for i in range(5):
                dq = q.copy()
                dq[i] += 0.05
                J[:, i] = (resid(dq) - r) / np.radians(0.05)
            q = q + np.clip(
                np.degrees(np.linalg.solve(J.T @ J + 1e-4 * np.eye(5), J.T @ -r)), -3, 3
            )
        return q

    seeds = [q0] + [
        np.r_[q0[0], a, b, c, q0[4]]
        for a in range(20, 100, 15)
        for b in range(-100, 0, 15)
        for c in range(40, 130, 15)
    ]
    found, last = [], "계산이 맞지 않음"
    for s in sorted(seeds, key=lambda s: np.linalg.norm(resid(s)))[:8]:
        q = refine(s.astype(float))
        T = frames(q)[-1][1]
        pos_mm = np.linalg.norm(T[:3, 3] - target) * 1000
        rot_deg = np.degrees(np.linalg.norm(_rot_err(R0, T[:3, :3])))
        if pos_mm > SHIFT_POS_MM or rot_deg > SHIFT_ROT_DEG:
            continue
        out = {sid: urdf_deg_to_raw(sid, q[sid - 1]) for sid in ARM_IDS}
        try:
            out = _validate(out, f"옮긴 쥐는 자세 (앞 {fwd_cm:+g} · 왼 {left_cm:+g}cm)")
        except PoseError as e:  # 실제 팔 가동범위 밖 → 다른 답
            last = str(e)
            continue
        found.append((np.abs(q - q0).max(), out))
    if found:  # 가르친 자세와 관절 차이가 가장 작은 답
        return min(found, key=lambda f: f[0])[1]
    raise PoseError(
        f"쥐는 자세를 앞 {fwd_cm:+g} · 왼 {left_cm:+g}cm 옮긴 자세를 못 찾았어요 ({last})"
    )


# ── 가르칠 때 실시간 안내: 집게 끝이 목표 자리에 왔나 (2026-12-08 사진으로 계산이 실제와 맞음 확인) ──
TARGET_LENS_CM = (11.0, 14.0)  # 렌즈 앞 이 범위 = 팔 중심 22.5~25.5cm (기준 12.5cm)
SIDE_OK_CM = 2.0  # 좌우로 이만큼까지
TILT_OK_DEG = 10.0  # 집게가 똑바로 아래에서 이만큼까지 기울어도 됨


def tip_report(raw):
    """진짜 팔 틱 → {lens: 렌즈 앞 cm, side: 왼쪽+ cm, tilt: 기울기°, ok: 셋 다 범위 안, tips: [고칠 말]}"""
    import config
    from arm_ik import arm_tip, tilt

    q = raw_to_deg(raw)
    p = arm_tip(q)
    lens = (p[0] - (config.DEPTH_CAM_X - config.ARM_OFFSET_X)) * 100  # 렌즈 = 팔 중심 앞 11.5cm
    side, t = p[1] * 100, math.degrees(tilt(q))
    q2 = q.copy()
    q2[3] += 2  # 손목을 조금 더 숙이면 기울기가 줄어드나 (방향 안내용)
    bend_helps = abs(math.degrees(tilt(q2))) < abs(t)
    tips = []
    lo, hi = TARGET_LENS_CM
    if lens < lo:
        tips.append(f"앞으로 {lo + 1.5 - lens:.0f}cm 더")
    elif lens > hi:
        tips.append(f"뒤로(차 쪽으로) {lens - hi + 1.5:.0f}cm")
    if abs(side) > SIDE_OK_CM:
        tips.append(
            f"{'오른쪽' if side > 0 else '왼쪽'}으로 {abs(side):.0f}cm (차 뒤에서 앞을 볼 때)"
        )
    if abs(t) > TILT_OK_DEG:
        tips.append("손목을 더 숙이기" if bend_helps else "손목을 덜 숙이기(세우기)")
    height = (
        p[2] + config.ARM_BASE_HEIGHT
    ) * 100  # 바닥에서 손끝(계산 기준점)까지 — 표시만 (기준 아님)
    return {"lens": lens, "side": side, "tilt": t, "height": height, "ok": not tips, "tips": tips}


def get_above(obj, spot, gripper=None, lift=LIFT_M):
    """재생용 물체 위 자세 = 가르친 쥐는 자세에서 자동 계산 (가르친 'above' 는 쓰지 않음, 기록용으로만 남음)"""
    return auto_above(get(obj, spot, "down", gripper), lift)


def _validate(raw, label):
    """관절 1~5 가 모두 있고, 0~4095 정수이고, 팔 가동범위(data/calibration.json) 안인지.
    범위 밖이면 우리 드라이버가 조용히 잘라서(clamp) 엉뚱한 자세가 되므로 여기서 거부 (GPT 리뷰 2026-12-08)"""
    try:
        clean = {int(k): int(v) for k, v in raw.items() if int(k) in ARM_IDS}
    except (TypeError, ValueError) as e:
        raise PoseError(f"{label}: 숫자가 아닌 값이 있어요 {raw}") from e
    missing = [s for s in ARM_IDS if s not in clean]
    if missing:
        raise PoseError(f"{label}: 관절 {missing} 값이 없어요")
    bad = [s for s, v in clean.items() if not 0 <= v <= 4095]
    if bad:
        raise PoseError(f"{label}: 관절 {bad} 값이 0~4095 밖이에요")
    from soarm.robot import Robot  # 가동범위 표 (calibration.json) 를 쓰는 같은 함수

    out = [s for s, v in clean.items() if Robot._clamp(s, v) != v]
    if out:
        raise PoseError(
            f"{label}: 관절 {out} 이 팔 가동범위 밖이에요 → 조금 안쪽 자세로 다시 가르치세요"
        )
    return clean
