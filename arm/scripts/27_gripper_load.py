"""그리퍼 모터 힘 재기 — '잡음' 판단 기준(arm_skills.GRASP_LOAD) 정하는 용도. 팔은 안 움직이고 집게만.

    python scripts/27_gripper_load.py --yes                빈손으로 닫았을 때 힘 → 원래대로 벌림
    python scripts/27_gripper_load.py --object --yes       물건을 쥐었을 때 힘 (집게 벌림 → 물건 넣고 Enter → 닫고 잼)
    python scripts/27_gripper_load.py --object --yes --rounds 3   물건 쥐기를 3번 (매번 Enter)

결과는 data/gripper_load.json 에 쌓임 (빈손 · 물건 이름별). 둘 다 재면 추천 기준값을 알려 줌:
  추천 = 빈손 가장 큰 값과 물건 가장 작은 값의 가운데 (둘이 겹치면 '힘으로는 구분 안 됨' 이라고 알려 줌)
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import GRASP_LOAD, GRASP_MIN  # noqa: E402  지금 쓰는 기준 (비교용)
from soarm import Robot, RobotError  # noqa: E402

if "--yes" not in sys.argv:
    sys.exit(__doc__)
OBJECT = "--object" in sys.argv  # True = 물건을 쥐고 잼
ROUNDS = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 1
NAME = (
    sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else "sponge_ball"
)  # 기록용 물건 이름
OPEN_PCT = 70  # 물건 넣을 때 벌리는 정도 (집기 때와 같음)
LOG = config.DATA_DIR / "gripper_load.json"


def close_and_measure(bot):
    """끝까지 닫기 → 3초 동안 0.5초마다 (닫힌 %, 힘) 기록 → 힘 목록 돌려줌"""
    bot.gripper(0, speed=300)  # 집기 때와 같은 속도로 끝까지 닫기 (물건에 막히면 멈춤)
    bot.wait_until_settled(timeout=4)
    loads = []
    for _ in range(6):
        time.sleep(0.5)
        pct, load = bot.gripper_percent(), bot.gripper_load()
        print(f"  닫힘 {pct}% · 힘 {load}")
        if load is not None:
            loads.append(load)
    return loads, pct


def save(kind, loads, pct):
    """data/gripper_load.json 에 이번 결과를 덧붙이고, 지금까지 전체 기록을 돌려줌"""
    data = json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else {}
    data.setdefault(kind, []).append(
        {
            "time": time.strftime("%Y-%m-%d %H:%M"),
            "pct": pct,
            "min": min(loads),
            "max": max(loads),
            "avg": round(sum(loads) / len(loads), 1),
        }
    )
    LOG.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def suggest(data):
    """빈손 기록과 물건 기록을 비교해서 기준값 추천"""
    empty = [r["max"] for r in data.get("empty", [])]  # 빈손일 때 나온 가장 큰 힘들
    held = [
        r["min"] for k, v in data.items() if k != "empty" for r in v if (r["pct"] or 0) <= GRASP_MIN
    ]  # 끝까지 닫힌(=말랑한) 물건만. 덜 닫힌 물건은 % 로 이미 '잡음'
    if not empty or not held:
        print(f"\n추천은 빈손·물건 둘 다 재야 나옵니다 (지금 기준 GRASP_LOAD={GRASP_LOAD}).")
        return
    hi_empty, lo_held = max(empty), min(held)
    print(f"\n빈손 최대 힘 {hi_empty} · 물건 최소 힘 {lo_held} (지금 기준 GRASP_LOAD={GRASP_LOAD})")
    if lo_held <= hi_empty:
        print(
            "⚠ 둘이 겹침 → 힘만으로는 구분이 안 됩니다. 패드를 붙이거나 닫힘 %(GRASP_MIN) 와 함께 봐야 함"
        )
    else:
        print(f"→ 추천 GRASP_LOAD = {round((hi_empty + lo_held) / 2)}  (arm_skills.py 에서 바꿈)")


try:
    bot = Robot(arm_port())
except RobotError as e:
    sys.exit(f"연결 실패: {e}")
try:
    start = bot.gripper_percent()  # 처음 열린 정도 (끝나고 되돌림)
    bot.torque(True)  # 지금 자세에서 잠금 (팔은 그대로)
    print(f"처음: {start}% · 힘 {bot.gripper_load()}  (닫힘 기준 GRASP_MIN={GRASP_MIN}%)")
    data = {}
    for r in range(ROUNDS if OBJECT else 1):
        if OBJECT:
            bot.gripper(OPEN_PCT, speed=300)  # 물건 넣을 수 있게 벌림
            bot.wait_until_settled(timeout=4)
            input(
                f"[{r + 1}/{ROUNDS}] 물건({NAME})을 집게 가운데에 넣고 손으로 살짝 받친 채 Enter: "
            )
        loads, pct = close_and_measure(bot)
        if not loads:
            print("  힘을 못 읽음 (선 연결 확인)")
            continue
        data = save(NAME if OBJECT else "empty", loads, pct)
        print(f"  → 이번: 힘 {min(loads)}~{max(loads)}, 닫힘 {pct}%")
        if OBJECT:
            bot.gripper(OPEN_PCT, speed=300)  # 놓기 (손으로 물건 받기)
            bot.wait_until_settled(timeout=4)
            time.sleep(1.0)
    bot.gripper(start or 0, speed=300)  # 처음 열린 정도로 되돌림
    bot.wait_until_settled(timeout=4)
    print(f"되돌림: {bot.gripper_percent()}% · 힘 {bot.gripper_load()}")
    suggest(data)
except KeyboardInterrupt:
    bot.stop()
finally:
    bot.close()
