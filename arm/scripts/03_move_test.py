"""2단계-①: 관절 하나를 조금(최대 10°) 움직였다가 제자리로 (처음 움직여 보기).

    python scripts/03_move_test.py fake               가상 팔
    python scripts/03_move_test.py COM5 base          실물, 베이스 관절
    python scripts/03_move_test.py COM5 elbow 5       팔꿈치를 5° 만

안전: 팔 주변 50cm 비우기. Ctrl+C 를 누르면 그 자리에서 멈춘다.
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent)
)  # 상위 폴더의 soarm, arm_port 를 찾게 함
from arm_port import arm_port  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

JOINTS = {
    "base": 1,
    "shoulder": 2,
    "elbow": 3,
    "wrist_pitch": 4,
    "wrist_roll": 5,
}  # 이름 → 모터 번호
MAX_STEP = 10  # 한 번에 움직일 수 있는 최대 각도 (안전 상한)

args = sys.argv[1:]
port = arm_port(args[0] if args else None)  # 위험한 포트(자동차 보드 등)면 여기서 멈춤
joint = args[1] if len(args) > 1 else "base"  # 움직일 관절 (기본: 베이스 = 좌우 회전)
step = float(args[2]) if len(args) > 2 else 10  # 몇 도 움직일지
if joint not in JOINTS:
    sys.exit(f"관절 이름은 {list(JOINTS)} 중 하나")
step = max(-MAX_STEP, min(MAX_STEP, step))  # 10° 넘게 적어도 10° 로 자름

try:
    bot = Robot(port, speed=150)  # speed 150 틱/초 ≈ 13°/초 (천천히)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

sid = JOINTS[joint]
try:
    bot.torque(True)  # 잠그기: '지금 위치'를 목표로 먼저 쓰고 켬 → 튀지 않음
    start = bot.angles()[sid]  # 시작 각도 기억
    print(f"{joint}: 지금 {start:.1f}°")

    bot.move(joint, start + step)  # 조금 움직이기 (관절 범위를 넘으면 SDK 가 잘라냄)
    bot.wait_until_settled()  # 도착할 때까지 기다림 (최대 5초)
    print(f"  {step:+.0f}° → {bot.angles()[sid]:.1f}°")

    bot.move(joint, start)  # 제자리로
    bot.wait_until_settled()
    print(f"  제자리 → {bot.angles()[sid]:.1f}°")
except KeyboardInterrupt:
    bot.stop()  # Ctrl+C: 목표 = 지금 위치 → 그 자리에서 멈춤 (토크는 켜진 채)
    print("\n멈춤")
finally:
    bot.close()  # 포트 닫기 (토크는 켜진 채 → 팔이 자세 유지)
