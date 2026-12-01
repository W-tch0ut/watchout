"""기본 자세로 접기 (다 접은 상태). 작업이 끝나면 · 차가 출발하기 전에 · 쉴 때 이것.

    python scripts/15_fold.py              계산만 (안 움직임): 지금 자세 → 접힌 자세까지 얼마나
    python scripts/15_fold.py --move       실물: 세 단계로 천천히 접기 (확인 Enter)
    python scripts/15_fold.py --move --yes 확인 없이 (원격 실행용)

세 단계: ① 손목 ② 팔꿈치 ③ 어깨 · 베이스 (팔 어느 부분도 시작보다 낮아지지 않는 순서 → 차체에 안 부딪힘)
접힌 뒤에도 토크는 켜 둔다 (차가 흔들려도 자세 유지). 멈추기: Ctrl+C
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills, fold_goals  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

move = "--move" in sys.argv
pos_args = [a for a in sys.argv[1:] if not a.startswith("--")]
port = arm_port(pos_args[0] if pos_args else None)
try:
    bot = Robot(port, speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

NAMES = {1: "베이스", 2: "어깨", 3: "팔꿈치", 4: "손목", 5: "손목 비틀기"}
try:
    goals, pos = fold_goals(bot), bot.positions()
    print(
        "접힌 자세까지:",
        "  ".join(f"{NAMES[s]} {(goals[s] - pos[s]) * 360 / 4096:+.0f}°" for s in range(1, 6)),
    )
    skills = ArmSkills(bot)
    if skills.is_folded():
        print("이미 접혀 있습니다")
    if not move:
        print("\n계산만 했습니다. 실제로 접으려면 --move")
        sys.exit(0)
    if "--yes" not in sys.argv:
        input("팔 주변에서 손을 떼고 Enter (Ctrl+C = 취소): ")
    bot.torque(True)  # 지금 위치에서 잠금 (튀지 않음)
    skills.fold(SLOW)
    print(
        "접기 끝 —",
        "접힌 자세 확인"
        if skills.is_folded()
        else "⚠ 접힌 자세와 차이가 있음 (막힌 곳이 없는지 확인)",
    )
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에서 유지)")
finally:
    bot.close()
