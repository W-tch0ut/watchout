"""손으로 쥐는 자세 가르치기 (차에 꽂힌 팔용, 리더 팔 없이) — 12/11 곰인형

    차 도커 mobile_arm 폴더에서:  python3 scripts/59_teach_by_hand.py teddy
    PC 에서는 바탕화면 '로봇팔 손으로 자세 가르치기' (teach_by_hand.bat → 59_run_on_car.sh)

순서: ① 집게 벌림 · 팔 관절 1~5 힘 풀기 → ② 사람이 팔을 잡고 쥐는 자세로 (두 손가락 사이에 물건)
      → ③ Enter → 3초 뒤 팔이 그 자리에 고정 → ④ 위치 점검(렌즈 앞 11~14cm · 좌우 ±2 · 기울기 ±10°)
      → s 저장 / r 다시 / q 그만 → ⑤ 물건을 치운 뒤 위로 올리고 접기
저장: data/grab_poses/<집게>/<물건>.json 의 '정면24' down (47 화면과 같은 파일 · 같은 원시 틱).
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import arm_skills  # noqa: E402
import taught_poses as tp  # noqa: E402
from arm_port import arm_port  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402

SPOT = "정면24"
OPEN_PCT = 100  # 곰인형은 두툼해서 끝까지 벌림
# 물건별 안내 (12/14 집게 교체 뒤 리모컨 · 안경집도 이 화면으로 다시 가르침)
HINTS = {
    "teddy": (
        "곰인형",
        "옆으로 또는 등을 대고 눕혀",
        "눕힌 곰인형의 몸통(목도리 바로 아래, 가장 두툼한 곳)이 두 손가락 가운데",
    ),
    "remote": (
        "리모컨",
        "가로로(시험 때와 같은 방향) 놓아",
        "리모컨 흰 테이프 2개(손가락 닿는 곳) 사이, 길이 가운데가 두 손가락 가운데",
    ),
    "glasses": (
        "안경집",
        "윤곽 테이프 안에 같은 방향으로 놓아",
        "안경집 노란 테이프(길이 가운데)가 두 손가락 가운데, 고정 손가락(TPU)과 약 1cm 띄움",
    ),
}


def ask(msg):
    return input(f"\n{msg}\n > ").strip().lower()


def main():
    obj = sys.argv[1] if len(sys.argv) > 1 else "teddy"
    tp.check_name(obj, "물건 이름")
    try:
        bot = Robot(arm_port(), speed=arm_skills.SLOW)
    except RobotError as e:
        sys.exit(f"팔 연결 실패: {e}")
    bot.torque(True)  # 지금 자리 그대로 잠금 (튀지 않게)
    skills = arm_skills.ArmSkills(bot, log=print)
    skills.use_roll = False
    print(f"\n[{obj}] 쥐는 자세 가르치기 — 집게 '{tp.current_gripper()}', 자리 '{SPOT}'")
    name, lay, where = HINTS.get(obj, (obj, "놓아", "물건 가운데가 두 손가락 가운데"))
    print(f"{name}은 차 렌즈 정면 약 12.5cm 바닥에 먼저 {lay} 두세요 (매번 같은 모습·방향).")
    raw = None
    try:
        if ask(f"집게를 {OPEN_PCT}% 벌려요. Enter = 진행, q = 그만") == "q":
            return
        bot.gripper(OPEN_PCT)
        time.sleep(1.5)
        while True:
            if ask("⚠ 팔을 손으로 받치세요. Enter 를 누르면 팔 힘이 풀려요 (q = 그만)") == "q":
                break
            for sid in tp.ARM_IDS:
                bot.torque(False, joint=sid)  # 집게(6)는 벌린 채 힘 유지
            ask(
                f"팔을 쥐는 자세로 옮기세요: {where},\n"
                "손가락 끝은 바닥에서 약 0.5cm 위 (말랑한 TPU 손가락 끝이 바닥에 닿아 휘지 않게).\n"
                "자세를 잡은 채로 Enter → 3초 뒤 팔이 그 자리에 고정돼요 (그동안 움직이지 마세요)"
            )
            for k in (3, 2, 1):
                print(f"   {k}...")
                time.sleep(1)
            raw = {sid: bot.driver.get_position(sid) for sid in tp.ARM_IDS}
            bot.torque(True)  # 읽은 그 자리에서 잠금
            rep = tp.tip_report(raw)
            print(
                f"\n   고정! 렌즈 앞 {rep['lens']:.1f}cm (목표 11~14) · 좌우 {rep['side']:+.1f}cm (±2) · "
                f"기울기 {rep['tilt']:+.0f}° (±10) · 손끝 높이 {rep['height']:.1f}cm"
            )
            print("   ✓ 셋 다 좋아요" if rep["ok"] else "   고칠 점: " + ", ".join(rep["tips"]))
            print(f"   관절 틱: {raw}")
            ans = ask("s = 저장   r = 다시 잡기   q = 저장 안 하고 그만")
            if ans == "s":
                f = tp.save(obj, SPOT, "down", raw, arm="car-hand")
                print(f"   저장했어요: {f}")
                break
            if ans == "q":
                raw = None
                break
        # 끝: 물건을 치우고 → 위로 → 접기
        if ask(f"{name}을 집게 사이에서 빼 주세요. Enter = 팔을 위로 올리고 접기") != "q":
            here = {sid: bot.driver.get_position(sid) for sid in tp.ARM_IDS}
            try:
                skills._move_sync(tp.auto_above(here), "위로", arm_skills.SLOW)
            except Exception as e:  # 위 자세 계산이 안 되면 바로 접기
                print(f"   (위로 올리기 건너뜀: {e})")
            skills.fold()
            print("접었어요.")
        else:
            print("팔은 고정된 채로 둬요. 차를 움직이기 전에 꼭 접으세요.")
    except (KeyboardInterrupt, EOFError):
        print("\n중단 → 팔을 지금 자리에 고정해요 (접지 않음)")
        bot.torque(True)


if __name__ == "__main__":
    main()
