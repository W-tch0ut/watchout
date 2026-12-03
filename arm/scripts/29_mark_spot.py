"""물건 놓을 자리 표시 — 팔이 '집는 자리'(팔 중심에서 앞 PICK_DIST, 정면) 바닥 가까이 내려가 집게를 벌리고 기다림.

    python scripts/29_mark_spot.py --yes

두 손가락 사이 바닥에 테이프로 표시 → Enter → 팔이 위로 비킨 뒤 기본 자세로 접힘.
자로 재면 '팔이 도는 중심' 을 찾기 어려워서 (2026-12-02 차 카메라에서 재서 11.5cm 어긋남) 만듦.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import ABOVE, OPEN, SLOW, ArmSkills  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

if "--yes" not in sys.argv:
    sys.exit(__doc__)
X0, Z_OBJ = config.PICK_DIST, -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT  # 26 · 16 과 같은 자리
try:
    bot = Robot(arm_port(), speed=SLOW)
except RobotError as e:
    sys.exit(f"팔 연결 실패: {e}")
skills = ArmSkills(bot)
try:
    bot.torque(True)  # 지금 위치에서 잠금 (튀지 않음)
    skills.grip(OPEN)  # 집게 벌림
    skills.reach((X0, 0.0, Z_OBJ + ABOVE), SLOW, "자리 위")
    skills.reach((X0, 0.0, Z_OBJ), SLOW, "바닥 근처")  # 손가락 끝이 바닥에서 약 3cm
    input(
        f"팔 중심에서 앞 {X0 * 100:.0f}cm 입니다. 두 손가락 사이 바닥에 표시한 뒤 손을 빼고 Enter: "
    )
    skills.reach((X0, 0.0, Z_OBJ + ABOVE), SLOW, "위로 비킴")
    skills.fold()  # 기본 자세 (접기)
    print("끝: 표시한 자리에 물건을 세우면 됩니다")
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에서 유지)")
except RobotError as e:
    bot.stop()
    print(f"\n팔 오류로 멈춤: {e}")
finally:
    bot.close()
