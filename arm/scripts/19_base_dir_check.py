"""베이스(좌우 회전) 방향 확인 — 설계도와 실물이 같은 쪽으로 도는지 (틀리면 집을 때 좌우가 거울처럼 뒤바뀜)

    python scripts/19_base_dir_check.py            계산만
    python scripts/19_base_dir_check.py --move     실물: 베이스만 설계도 기준 +15° → 확인 → 제자리

설계도(URDF)에서는 베이스 +15° = 팔이 '오른쪽' 으로 돈다 (차 뒤에서 앞을 볼 때 기준, 시계 방향).
실물도 오른쪽으로 돌면 OK. 왼쪽으로 돌면 config 에서 베이스 방향을 뒤집어야 한다 (알려 주기).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_ik import TICKS_PER_DEG, current_urdf_deg  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from soarm.kinematics import fk  # noqa: E402

STEP = 15.0
try:
    bot = Robot(arm_port(), speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")
try:
    q = current_urdf_deg(bot)
    q2 = q.copy()
    q2[0] += STEP
    y1, y2 = fk(q)[1], fk(q2)[1]
    print(
        f"설계도 계산: 베이스 {q[0]:.0f}° → {q2[0]:.0f}°  손끝이 {'오른쪽' if y2 < y1 else '왼쪽'}으로 {abs(y2 - y1) * 100:.1f}cm"
    )
    if "--move" not in sys.argv:
        print("계산만 했습니다. 실제로 하려면 --move")
        sys.exit(0)
    input("팔 주변을 비웠으면 Enter: ")
    bot.torque(True)
    start = bot.driver.get_position(1)
    skills = ArmSkills(bot)
    skills._move({1: start + int(round(STEP * TICKS_PER_DEG))}, f"베이스 +{STEP:.0f}°", SLOW)
    ans = (
        input("차 '뒤에서 앞을 볼 때' 팔이 어느 쪽으로 돌았나요? [r = 오른쪽 / l = 왼쪽]: ")
        .strip()
        .lower()
    )
    skills._move({1: start}, "제자리", SLOW)
    if ans.startswith("r"):
        print("✓ 설계도와 같은 방향입니다. 좌우 계산을 믿어도 됩니다.")
    elif ans.startswith("l"):
        print(
            "✗ 반대 방향입니다. 이 결과를 알려 주세요 (config 에 베이스 방향 뒤집기를 넣어야 함)."
        )
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤")
finally:
    bot.close()
