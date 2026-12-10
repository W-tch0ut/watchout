"""관절 범위 재기 → data/calibration.json (이 팔 전용). 모터에는 아무것도 쓰지 않는다 (읽기만).

    python scripts/10_measure_range.py /dev/ttyACM0      (Pi)
    python scripts/10_measure_range.py COM4              (윈도우)

언제: 처음 쓰는 팔, 또는 '각도가 범위 밖' 처럼 보일 때.
순서: 토크 풀림 → 손으로 관절 1~4 를 끝에서 끝까지 천천히 → Enter → 그리퍼 닫기 · 열기
주의: 범위를 바꾸면 예전에 저장한 자세(poses.json)는 다시 가르쳐야 한다.
"""

import json
import shutil
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_port import arm_port  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from soarm.driver_sdk import CALIBRATION_FILE  # noqa: E402

MARGIN = 23  # 끝에서 이만큼(틱, 약 2°) 안쪽까지만 쓰게 (끝에 부딪히지 않게)
MIN_SPAN = 400  # 이보다 좁게 움직였으면 '덜 움직였다' 로 보고 저장 안 함 (약 35°)
NAMES = {1: "Base(좌우)", 2: "Shoulder(어깨)", 3: "Elbow(팔꿈치)", 4: "Wrist Pitch(손목 위아래)"}

port = arm_port(sys.argv[1] if len(sys.argv) > 1 else None)
if port.lower() == "fake":
    sys.exit("가상 팔은 범위를 잴 필요가 없습니다")
try:
    bot = Robot(port)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

lo, hi, prev = {}, {}, {}  # 관절별 가장 작은 값 · 가장 큰 값 · 직전 값
seam = set()  # 0↔4095 경계를 넘은 관절 (이 방식으로는 못 잼)
done = threading.Event()

try:
    input("팔을 한 손으로 받치세요. 준비되면 Enter (토크를 풉니다): ")
    bot.torque(False)  # 손으로 움직일 수 있게
    print("\n관절 1~4 를 하나씩, 끝에서 끝까지 천천히 움직이세요. 다 했으면 Enter.\n")
    threading.Thread(
        target=lambda: (input(), done.set()), daemon=True
    ).start()  # Enter 기다리는 일꾼
    while not done.is_set():
        pos = bot.positions()  # 서보 값 읽기 (0~4095)
        for sid in NAMES:
            p = pos.get(sid)
            if p is None:
                continue
            if sid in prev and abs(p - prev[sid]) > 2048:  # 한 번에 반 바퀴 넘게 바뀜 = 경계를 넘음
                seam.add(sid)
            prev[sid] = p
            lo[sid] = min(lo.get(sid, p), p)
            hi[sid] = max(hi.get(sid, p), p)
        line = "  ".join(
            f"{sid}:{(hi[sid] - lo[sid]) * 360 / 4096:5.0f}°" for sid in NAMES if sid in lo
        )
        print(f"\r움직인 폭  {line}   ", end="", flush=True)
        time.sleep(0.05)
    print("\n")

    input("그리퍼를 손으로 끝까지 '닫고' Enter: ")
    g_closed = bot.positions()[6]
    input("그리퍼를 손으로 끝까지 '열고' Enter: ")
    g_open = bot.positions()[6]
except KeyboardInterrupt:
    print("\n중단 — 아무것도 저장하지 않았습니다")
    bot.torque(True)
    bot.close()
    sys.exit(1)

# ── 결과 확인 ────────────────────────────────────────────────────────────
problems = []
joints = {}
for sid, name in NAMES.items():
    span = hi.get(sid, 0) - lo.get(sid, 0)
    if sid in seam:
        problems.append(f"{name}: 0/4095 경계를 넘음 → 강사 확인 후 calibrate 필요")
    elif span < MIN_SPAN:
        problems.append(f"{name}: {span * 360 / 4096:.0f}° 만 움직임 (끝에서 끝까지 다시)")
    else:
        joints[str(sid)] = {"min": lo[sid] + MARGIN, "max": hi[sid] - MARGIN}
joints["5"] = {"min": 0, "max": 4095}  # 손목 비틀기는 한 바퀴 전체
g_lo, g_hi = sorted([g_closed, g_open])
if g_hi - g_lo < 300:
    problems.append(f"그리퍼: 닫힘·열림 차이가 작음 ({g_hi - g_lo} 틱)")
else:
    joints["6"] = {"min": g_lo, "max": g_hi, "flip": g_closed > g_open}  # flip = 닫힌 쪽이 큰 값

for sid in sorted(joints, key=int):
    j = joints[sid]
    print(f"  {sid}  {j['min']:5d} ~ {j['max']:5d}" + ("   (flip)" if j.get("flip") else ""))

if problems:
    print("\n저장하지 않았습니다:\n  - " + "\n  - ".join(problems))
else:
    ans = input("\n이 값으로 저장할까요? [y/N] ").strip().lower()
    if ans == "y":
        if CALIBRATION_FILE.exists():  # 예전 파일 백업
            bak = CALIBRATION_FILE.with_name(f"calibration.bak_{datetime.now():%Y%m%d_%H%M%S}.json")
            shutil.copy2(CALIBRATION_FILE, bak)
            print("백업:", bak.name)
        CALIBRATION_FILE.write_text(
            json.dumps(
                {
                    "robot": "so101_mobile",
                    "source": "scripts/10_measure_range.py (손으로 측정, 모터에는 안 씀)",
                    "savedAt": datetime.now().isoformat(timespec="seconds"),
                    "joints": joints,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print("저장:", CALIBRATION_FILE)
        print("→ 자세(poses.json)가 있었다면 04_teach_poses.py 로 다시 가르치세요")
    else:
        print("저장 안 함")

input("\n팔을 받치세요. Enter 를 누르면 지금 자세에서 잠급니다: ")
bot.torque(True)  # 지금 위치에서 잠금 (튀지 않음)
bot.close()
print("잠갔습니다.")
