"""2단계-②: 손으로 팔 자세를 잡고 이름 붙여 저장 (티칭). 저장 위치: data/poses.json

    python scripts/04_teach_poses.py COM5                     아래 고정 자세 4개를 차례로
    python scripts/04_teach_poses.py COM5 --countdown 5       Enter 대신 5초 세고 자동 저장 (두 손으로 잡을 때)
    python scripts/04_teach_poses.py COM5 --only handover     한 자세만 다시 저장
    python scripts/04_teach_poses.py --list                   저장된 자세 보기 (팔 연결 안 함)

주의: 토크가 풀리면 팔이 제 무게로 처진다 → 한 손으로 꼭 받치기.
물체를 집는 위치는 가르치지 않는다 — 카메라가 찾은 좌표로 그때그때 계산한다 (arm_skills.pick_at).
팔을 차에 올린 뒤에는 높이가 바뀌므로 자세를 다시 저장해야 한다.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_port import arm_port  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

# 자동차 위 로봇팔에 필요한 자세들 (순서대로 가르침)
POSES = {
    "drive_fold": "빈손 주행 자세 — 최대한 접어서 차 위에 낮게 (빈손으로 달릴 때 항상)",
    "carry": "물건 들고 주행 — 그리퍼를 몸(차 가운데) 쪽으로 붙여 흔들려도 안 떨어지게",
    "look": "찾기 자세 — 손목 카메라가 차 앞 바닥을 내려다보게",
    "handover": "건네기 자세 — 앞으로 뻗어 사람 가슴~허리 높이 (팔을 다 펴지 말고 조금 여유)",
}

args = sys.argv[1:]

if "--list" in args:  # 팔 없이 저장된 자세만 보기
    from soarm.robot import POSES_FILE

    bot = Robot("fake")  # 파일 읽기만 하려고 가상 팔 사용
    bot.poses_file = POSES_FILE  # 단, 보여 줄 것은 '실물 팔' 자세 파일
    print(f"({POSES_FILE})")
    for name, p in bot.poses().items():
        a = p["angles"]
        print(
            f"{name:13s} "
            + " ".join(f"{a[i]:7.1f}" for i in range(1, 6))
            + f"   ({p.get('timestamp', '')})"
        )
    sys.exit(0)

countdown = int(args[args.index("--countdown") + 1]) if "--countdown" in args else 0
names = [args[args.index("--only") + 1]] if "--only" in args else list(POSES)
port_arg = next(
    (a for a in args if not a.startswith("--") and a not in names and not a.isdigit()), None
)
port = arm_port(port_arg)

try:
    bot = Robot(port)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

try:
    input("팔을 한 손으로 받치세요. 준비되면 Enter (토크를 풉니다): ")
    bot.torque(False)  # 토크 풀기 → 손으로 움직일 수 있음
    print("토크를 풀었습니다.\n")
    for name in names:
        print(f"[{name}] {POSES.get(name, '')}")
        if countdown:  # 두 손이 다 필요할 때: 숫자 세고 자동 저장
            for k in range(countdown, 0, -1):
                print(f"  {k}..", end="", flush=True)
                time.sleep(1)
            print()
        else:
            input("  자세를 잡고 Enter: ")
        bot.save_pose(name)  # 지금 자세를 data/poses.json 에 저장
        a = bot.poses()[name]["angles"]
        print(
            "  저장:",
            " ".join(f"{a[i]:6.1f}" for i in range(1, 6)),
            f"  그리퍼 {bot.gripper_percent()}%\n",
        )
except KeyboardInterrupt:
    print("\n중단 (여기까지 저장된 자세는 남아 있음)")
finally:
    bot.torque(True)  # 마지막 자세에서 다시 잠그기 (팔이 떨어지지 않게)
    print("팔을 잠갔습니다.")
    bot.close()
