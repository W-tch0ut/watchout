"""좌표 정확도 확인: 손끝을 (x, y, z) cm 에 보내고, 자로 재서 맞는지 본다 (임무 전에 꼭!)

    python scripts/05_reach_test.py 22 0 5              계산만 (팔 안 움직임): 닿는지 · 관절 각도
    python scripts/05_reach_test.py 22 0 5 --move       실물을 천천히 그 자리로 → 3초 멈춤 → 자로 재기

좌표 (cm, 팔 받침 기준): x = 앞, y = 왼쪽, z = 위 (받침 바닥 = 0)
책상 위에서는 z 를 2cm 이상으로 (책상을 누르지 않게). 차 위에서는 바닥이 z = -ARM_BASE_HEIGHT
재는 법: 받침 가운데에서 집게 두 손가락 '사이' 끝까지. 2cm 넘게 틀리면 알려 주기 (보정값 조정)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arm_ik import arm_tip, check_reach, current_urdf_deg, plan_reach  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
move = "--move" in sys.argv
if len(args) < 3:
    sys.exit(__doc__)
x, y, z = (float(v) / 100 for v in args[:3])  # cm → m
port = arm_port(args[3] if len(args) > 3 else ("fake" if not move else None))

if move and z < 0.02 and "--allow-low" not in sys.argv:
    sys.exit(
        "z 가 2cm 보다 낮습니다 (책상 · 바닥에 부딪힘 위험). 차 위에서 바닥을 잡을 때만 --allow-low"
    )

ok, why = check_reach((x, y, z))
print(f"목표 ({x * 100:.0f}, {y * 100:.0f}, {z * 100:.0f}) cm → {why}")
if not ok:
    sys.exit(1)

try:
    bot = Robot(port, speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")
try:
    bot.torque(True)
    print(
        "지금 손끝(계산):",
        (arm_tip(current_urdf_deg(bot)) * 100).round(1),
        "cm  (팔이 도는 중심 기준)",
    )
    goals = plan_reach(bot, (x, y, z))
    if goals is None:
        sys.exit("계산 실패 (자세를 못 찾음)")
    print("보낼 서보 값:", goals)
    if not move:
        print("\n계산만 했습니다. 실제로 움직이려면 --move (팔 주변 50cm 비우기)")
        sys.exit(0)
    input("팔 주변을 비웠으면 Enter (Ctrl+C = 취소): ")
    skills = ArmSkills(bot)
    skills.reach((x, y, z), SLOW)
    reached = arm_tip(current_urdf_deg(bot)) * 100
    print(f"도착(계산상) {reached.round(1)} cm  ← 이제 자로 재서 비교하세요")
    input("다 쟀으면 Enter (그 자리에 그대로 둠. 접으려면 04 의 drive_fold 로): ")
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤")
finally:
    bot.close()
