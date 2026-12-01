"""1단계-②: 모터 6개 점검 (읽기만 함 — 팔이 움직이지 않음).

    python scripts/02_check_motors.py            (Pi: /dev/so_arm 사용)
    python scripts/02_check_motors.py fake       (팔 없이 가상 팔로 시험)
    python scripts/02_check_motors.py COM5       (윈도우 노트북에 꽂았을 때)

팀 저장소의 check_motors.py 와 같은 일을 하지만, 포트를 arm_port 로 안전하게 고른다.
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent)
)  # 상위 폴더의 soarm, arm_port 를 찾게 함
from arm_port import arm_port  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from soarm.driver_sdk import JOINT_IDS, JOINT_NAMES  # noqa: E402

port = arm_port(sys.argv[1] if len(sys.argv) > 1 else None)  # 위험한 포트면 여기서 멈춤
try:
    bot = Robot(port)  # 연결 + 모터 6개 응답 확인 (토크는 건드리지 않음)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

try:
    st = bot.status()  # 모터별 위치·전압·온도 읽기
    angles = bot.angles()  # 모터별 각도 (0° = 가운데)
    print(f"포트 {port}  ({'실제 팔' if bot.real else '가상 팔'})\n")
    print(f"  {'ID':<3}{'관절':<13}{'각도':>8}{'전압':>8}{'온도':>6}")
    volts = []
    for sid in JOINT_IDS:
        s = st.get(sid, {})
        v = s.get("voltage") or 0
        volts.append(v)
        print(
            f"  {sid:<3}{JOINT_NAMES[sid - 1]:<13}{angles[sid]:>7.1f}°{v:>7.1f}V{s.get('temperature', 0):>5}℃"
        )
    avg = sum(volts) / len(volts)
    print(f"\n평균 전압 {avg:.1f}V")
    if avg < 10.5:  # 12V형 팔인데 전압이 낮으면 (배터리 부족·변환기 문제)
        print(
            "⚠ 12V형 팔 기준으로 전압이 낮습니다. 배터리 충전 상태와 전압 변환기 출력을 확인하세요."
        )
    else:
        print("정상: 모터 6개가 모두 응답했습니다.")
finally:
    bot.close()  # 포트를 꼭 닫아 다른 프로그램이 쓸 수 있게 함
