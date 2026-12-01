"""눈으로 하는 각도 확인 (자 없이): 팔을 '0 자세' 로 보내고 모양을 본다.

    python scripts/08_zero_check.py            계산만 (안 움직임): 지금 자세 · 0 자세까지 얼마나 움직일지
    python scripts/08_zero_check.py --move     실물: 천천히 0 자세로 → 확인 → Enter 로 원래 자세로 돌아감

0 자세 (PPT 하드웨어 덱): 윗팔은 똑바로 위, 아랫팔 · 손목 · 집게는 앞으로 수평  →  ⌐ 모양
  맞으면  = 각도 계산이 맞음 (좌표로 집기를 믿어도 됨)
  기울면  = 어느 관절이 몇 도쯤 기울었는지 알려 주기 → 보정값으로 고침
안전: 손끝이 앞으로 약 39cm, 받침보다 22cm 위까지 나간다 → 앞쪽 50cm 비우기
베이스(좌우)와 손목 비틀기는 지금 그대로 둔다 (위아래 관절 2 · 3 · 4 만 움직임)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_ik import current_urdf_deg, urdf_deg_to_raw  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from soarm.kinematics import fk  # noqa: E402

move = "--move" in sys.argv
port = arm_port(
    None
    if move
    else (sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else None)
)
try:
    bot = Robot(port, speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

try:
    q = current_urdf_deg(bot)
    print(
        f"지금 관절(도): 어깨 {q[1]:.0f}  팔꿈치 {q[2]:.0f}  손목 {q[3]:.0f}   → 손끝(계산) {(fk(q) * 100).round(0)} cm"
    )
    goals = {sid: urdf_deg_to_raw(sid, 0.0) for sid in (2, 3, 4)}
    print(
        f"0 자세로 가려면: 어깨 {-q[1]:+.0f}°  팔꿈치 {-q[2]:+.0f}°  손목 {-q[3]:+.0f}° 움직임  (서보 {goals})"
    )
    zero = q.copy()
    zero[1:4] = 0
    print(f"0 자세 손끝(계산): {(fk(zero) * 100).round(0)} cm")
    if not move:
        print("\n계산만 했습니다. 실제로 하려면 --move (앞쪽 50cm 비우기)")
        sys.exit(0)

    input("\n앞쪽 50cm 를 비웠으면 Enter (Ctrl+C = 취소): ")
    bot.torque(True)
    start = {sid: bot.driver.get_position(sid) for sid in (2, 3, 4)}  # 돌아올 자리
    skills = ArmSkills(bot)
    skills._move(goals, "0 자세", SLOW)
    print("\n지금 모양을 보세요:")
    print(
        "  ① 윗팔(어깨~팔꿈치)이 똑바로 위?    ② 아랫팔(팔꿈치~손목)이 바닥과 수평?    ③ 손목 · 집게도 수평?"
    )
    input("확인했으면 Enter → 원래 자세로 천천히 돌아갑니다: ")
    skills._move(start, "원래 자세", SLOW)
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에서 유지)")
finally:
    bot.close()
