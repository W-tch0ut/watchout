"""'한 번 재고 옮겨 집기' 시험 (taught_grab.py, 2026-12-10). 바탕화면 '로봇팔 옮겨 집기 시험' → taught_grab_test.bat

① 기준 기록 (물건마다 한 번):  물건을 ㄱ자 테이프(가르친 자리)에 놓고 Enter → 팔이 위에서 5번 사진
② 5자리 시험:  화면이 말하는 테이프(가운데 · 앞3 · 뒤3 · 왼3 · 오른3)에 놓고 Enter → 재고 · 집고 · 내려놓음
   결과는 data/taught_grab_trials.csv (사람이 본 성공 y/n 도 같이). 통과 = 20번 중 18번 · 자리마다 4번 중 3번

  python scripts/53_taught_grab_test.py remote --ref
  python scripts/53_taught_grab_test.py remote --repeat 20
"""

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import arm_skills
import config
import taught_grab as tg
from soarm import Robot, RobotError

SPOTS = [("가운데", 0, 0), ("앞3", 3, 0), ("뒤3", -3, 0), ("왼3", 0, 3), ("오른3", 0, -3)]
CSV = config.DATA_DIR / "taught_grab_trials.csv"
FIELDS = [
    "시각",
    "물건",
    "자리",
    "놓은앞cm",
    "놓은왼cm",
    "잰앞cm",
    "잰왼cm",
    "프로그램",
    "이유",
    "사람판정",
    "메모",
]

ap = argparse.ArgumentParser(description="한 번 재고 옮겨 집기 시험")
ap.add_argument("obj", choices=["remote", "glasses", "teddy"], help="물건")
ap.add_argument("--ref", action="store_true", help="기준 기록 (물건을 ㄱ자 테이프에 놓고)")
ap.add_argument("--repeat", type=int, default=20, help="시험 횟수 (5자리를 차례로)")
SPOT_EN = {
    "center": "가운데",
    "front3": "앞3",
    "back3": "뒤3",
    "left3": "왼3",
    "right3": "오른3",
}  # 차로 한글을 안 보내려고
ap.add_argument("--spot", choices=list(SPOT_EN), help="이 자리만 되풀이 (12-11 단계 시험)")
ap.add_argument(
    "--mode",
    choices=["none", "coarse", "servo"],
    help="집기 방식: none = A안(보정 없이 가르친 자세) · coarse = 15cm 한 번 재기 · servo = B안(가까이 다시 보고 고치기). 안 주면 기준에 맞춰 자동",
)
ap.add_argument(
    "--show",
    action="store_true",
    help="A안 받침 만들기: 팔이 집는 자리로 내려가 집게를 벌리고 기다림 → 그 자리에 리모컨을 놓고 둘레에 받침 · 테이프",
)
ap.add_argument(
    "--angles",
    action="store_true",
    help="각도 시험(12-14): 집는 자리 가운데에 두고 0 · ±10 · ±20 · ±25 · ±30° 로 돌려 놓으며 집기 (받침 없이)",
)
ap.add_argument(
    "--clear",
    action="store_true",
    help="벌린 채 내려가 보기(12-14 핀레이한쪽): 집게를 다 벌리고 3cm · 1cm · 집는 자리에서 멈추며 고정 손가락이 물건에 얹히지 않는지 봄 (닫지 않음, 카메라 안 씀)",
)
ap.add_argument(
    "--look",
    action="store_true",
    help="찾기만: 팔은 위에서 보고 잰 값만 알려 줌 (집지 않음, 12-11 GPT 단계 시험)",
)
args = ap.parse_args()
if args.spot:
    SPOTS = [sp for sp in SPOTS if sp[0] == SPOT_EN[args.spot]]
if args.angles:  # 12-14 GPT: 손목 고정(A안)으로 얼마나 삐뚤어도 잡히나 — 가운데에 두고 각도만 바꿈 (차에서 볼 때 시계방향 = +)
    SPOTS = [(f"{a:+d}°" if a else "0°", 0, 0) for a in (0, 10, -10, 20, -20, 25, -25, 30, -30)]
LABEL = {"remote": "리모컨", "glasses": "안경집", "teddy": "곰인형"}[args.obj]
# 12-14: 곰인형은 흰 테이프 없이 모델 상자로 잼 (taught_grab.locate_mode)
PUT_HINT = (
    f"{LABEL} 을 가르칠 때와 같은 모습 · 방향으로 눕혀 두 손가락 가운데에 놓고"
    if args.obj == "teddy"
    else f"{LABEL} 의 흰 테이프 두 개가 두 손가락 끝 바로 아래에 오게 놓고"
)


class _Tee:
    """화면에 나오는 글을 파일에도 (12-11: 사용자가 기록을 복사해 주지 않아도 Claude 가 차에서 읽게)"""

    def __init__(self, stream, f):
        self.stream, self.f = stream, f

    def write(self, text):
        self.stream.write(text)
        self.f.write(text)
        self.f.flush()
        return len(text)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


LOG_DIR = config.DATA_DIR / "taught_grab_logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
_log_f = open(
    LOG_DIR
    / f"{datetime.now():%m%d_%H%M%S}_{args.obj}{'_ref' if args.ref else ''}{'_clear' if args.clear else ''}.txt",  # noqa: SIM115
    "w",
    encoding="utf-8",
)
sys.stdout = _Tee(sys.stdout, _log_f)


def ask(msg):
    return input(f"\n{msg}\n  (Enter = 진행, q = 그만) > ").strip().lower()


from arm_port import arm_port  # noqa: E402

try:
    bot = Robot(arm_port(), speed=arm_skills.SLOW)
except RobotError as e:
    sys.exit(f"팔 연결 실패: {e}\n'집기 시험' · '자세 가르치기' 창이 켜져 있으면 먼저 닫으세요.")
bot.torque(True)
skills = arm_skills.ArmSkills(bot, log=print)
skills.use_roll = False


# 손목 카메라는 처음부터 끝까지 하나만 열어 두고 화면을 브라우저로 보여 줌 (http://127.0.0.1:8097, 터널은 .bat 가)
EYES = None
if not args.clear:  # 벌린 채 내려가 보기는 카메라가 필요 없음
    camera_only = tg.locate_mode(args.obj) == "tape"
    print("손목 카메라 켜는 중... (화면: 브라우저 http://127.0.0.1:8097)")
    EYES = tg.WristEyes(log=print, live=True, camera_only=camera_only).__enter__()
    EYES.status = "ready"


def eyes():
    import contextlib

    return contextlib.nullcontext(EYES)


def put_back(above, down):
    """든 물건을 같은 자리에 내려놓고 위로 (다음 회차 준비)"""
    skills._move_sync(down, "내려놓기", arm_skills.SLOW, allow_block=True)
    skills.grip(arm_skills.OPEN)
    skills._move_sync(above, "위로 비킴", arm_skills.SLOW)


CLEAR_CSV = config.DATA_DIR / "clear_check.csv"


def clear_check():
    """12-14 벌린 채 내려가 보기 (GPT 상의): '집은 채로' 가르친 자세라 고정 손가락(TPU)이 물건 위에 얹힐 수 있는지 본다.
    ① 물건 없이 집는 자리로 내려가 멈춤 → 사람이 물건을 두 손가락 가운데에 놓고 둘레에 테이프
    ② 위로 → 3cm · 1cm · 집는 자리에서 한 번씩 멈추며 내려감. 집게는 끝까지 닫지 않음.
    막히면(무게가 걸리면) 그 자리에서 멈춤 — 손가락이 물건 · 바닥을 누른다는 뜻"""
    import taught_poses

    with tg._with_preset(args.obj) as preset:  # 물건별 설정 (벌림 100% 등)
        above, down = tg.poses(
            args.obj, 0, 0, preset
        )  # 위 자세(6cm 위) · 집는 자세 (보여 주기 = 가르친 자리)
        # 12-14 19:50: 실제 집기와 똑같이 — 위 자세에서 처짐을 덧보내 맞추고, 내려갈 때는 고정 손가락 여유만큼 옮김
        clear = tg.fixed_clear_cm(preset)
        c_above, c_down = tg.poses(args.obj, clear, 0, preset) if clear else (above, down)
        steps = [
            ("3cm 위", taught_poses.auto_above(c_down, lift=0.03)),
            ("1cm 위", taught_poses.auto_above(c_down, lift=0.01)),
            ("집는 자리", c_down),
        ]
        print(
            f"\n[벌린 채 내려가 보기] 집게: '{taught_poses.current_gripper()}' · 물건: {LABEL} · 고정 손가락 여유 {clear:+g}cm (앞 +)"
        )
        print(f"  {LABEL} 는 아직 손에 들고 계세요. 바닥에 다른 물건이 없게 치워 주세요.")
        if (
            ask("준비됐으면 Enter → 팔이 집게를 다 벌리고 '물건 없이' 집는 자리로 내려가 멈춰요")
            == "q"
        ):
            return
        skills.grip(arm_skills.DESCEND_OPEN)  # 집게 다 벌리기
        skills.move_safely(above, "집는 자리 위 (가르친 자세)", avoid_car=True)
        comp = tg._settle_hook(skills, print)(above, "집는 자리 위")  # 실제 집기와 같은 처짐 맞추기
        down_c = {s: down[s] + comp.get(s, 0) for s in down}
        if (
            skills._move_sync(down_c, "물건 없이 집는 자리로", arm_skills.SLOW, allow_block=True)
            == "blocked"
        ):
            skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
            print(
                "\n✗ 물건 없이 내려가다 막혔어요 → 손끝이 바닥에 닿아요. 이 물건 자세는 다시 가르쳐야 해요."
            )
            return
        print("\n  ▶ 옆에서 보세요: TPU 손끝이 바닥에 닿지 않고 조금(약 0.5cm) 떠 있나요?")
        print(
            f"  ▶ {LABEL} 를 두 손가락 가운데에 살살 놓고 (손가락에 닿지 않게), 둘레에 테이프를 붙이세요."
        )
        print("    그다음 손을 완전히 빼 주세요. (팔은 Enter 를 누를 때까지 움직이지 않아요)")
        if ask("다 붙이고 손을 뺐으면 Enter → 팔이 위로 올라가요") == "q":
            skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
            return
        skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
        if (
            ask(
                f"{LABEL} 는 건드리지 마세요. Enter → 3cm · 1cm · 집는 자리에서 한 번씩 멈추며 내려가요"
            )
            == "q"
        ):
            return
        stopped = ""
        if clear:
            skills._move_sync(c_above, "여유만큼 옮긴 위 자세", arm_skills.SLOW)
        comp = tg._settle_hook(skills, print)(c_above, "내려가기 전 위")
        for name, pose in steps:
            pose = {s: pose[s] + comp.get(s, 0) for s in pose}
            if (
                skills._move_sync(pose, f"{name}까지 내려가기", arm_skills.SLOW, allow_block=True)
                == "blocked"
            ):
                stopped = f"{name} 에서 막힘"
                print(
                    f"\n✗ '{name}' 에서 막혔어요 → 손가락이 물건이나 바닥을 누르고 있어요. 어느 손가락인지 봐 주세요."
                )
                break
            print(f"\n  [{name}] 옆에서 보세요:")
            print(
                f"   - 고정 손가락(TPU)이 {LABEL} 윗면이나 모서리 '위' 에 있지 않고 옆으로 비켜 있나요?"
            )
            print(f"   - 움직이는 손가락(회색)도 {LABEL} 옆으로 비켜 있나요?")
            print(f"   - {LABEL} 위치가 테이프 안에서 밀리지 않았나요?")
            if ask("괜찮으면 Enter (다음 높이로), 걸릴 것 같으면 q (여기서 멈춤)") == "q":
                stopped = f"{name} 에서 사람이 멈춤"
                break
        if not stopped:
            print("\n✓ 집는 자리까지 걸리지 않고 내려갔어요. (집게는 닫지 않았어요)")
        ok = (
            input("  사람이 보기에 '양쪽 손가락 모두 물건에 안 걸림' ? (y/n) > ").strip().lower()
            == "y"
        )
        memo = input(
            "  메모: 흰 손가락이 리모컨 위로 몇 mm 들어왔나요? (예: 흰 쪽 8mm 얹힘 / 흰 쪽 5mm 떨어짐) > "
        ).strip()
        # 12-15: 원격 창에서 한글을 지우다 반쪽 글자가 남으면 저장이 통째로 실패했음 → 깨진 글자는 ? 로 바꿔 저장
        memo = memo.encode("utf-8", "replace").decode("utf-8")
        skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
    new = not CLEAR_CSV.exists()
    with CLEAR_CSV.open(
        "a", newline="", encoding="utf-8-sig"
    ) as f:  # 결과 기록 (Claude 가 차에서 읽음)
        w = csv.DictWriter(f, ["시각", "집게", "물건", "멈춘곳", "사람판정", "메모"])
        if new:
            w.writeheader()
        w.writerow(
            {
                "시각": datetime.now().strftime("%m-%d %H:%M:%S"),
                "집게": taught_poses.current_gripper(),
                "물건": args.obj,
                "멈춘곳": stopped or "끝까지",
                "사람판정": "안 걸림" if ok else "걸림",
                "메모": memo,
            }
        )
    print(f"\n기록: {CLEAR_CSV}")
    print(
        "결과(특히 몇 mm 걸리는지)를 Claude 에게 알려 주세요. 걸리면 프로그램에서 몇 mm 옮겨 줄 수 있어요."
    )


try:
    if args.clear:
        clear_check()
    elif args.show:
        print(
            f"\n[A안 받침 만들기] 팔이 '집는 자리' 로 내려가 집게를 벌리고 멈춰요. {LABEL} 는 손에 들고 계세요."
        )
        if ask("준비됐으면 Enter") != "q":

            def wait_show():
                print(f"\n  ▶ {PUT_HINT}, 손을 빼 주세요.")
                print(
                    "  ▶ 리모컨을 건드리지 말고 둘레(앞 · 뒤 · 오른쪽 끝)에 받침을 대고 바닥에 테이프로 붙이세요."
                )
                print("    받침 높이는 1cm 이하 — 손가락이 리모컨 옆으로 들어갈 자리를 막지 않게")
                return ask("다 붙였으면 Enter → 팔이 위로 비킵니다") != "q" or True

            try:
                tg.show_spot(skills, args.obj, wait_show)
            except tg.TaughtGrabError as e:
                print(f"  {e}")
        print("\n이제 8번(A안 10번 집기)을 해 보세요. 매번 리모컨을 받침에 다시 끼워 넣으면 돼요.")
    elif args.ref:
        print(
            f"\n[기준 기록] 주변 물건(안경집 등)은 30cm 밖으로 치워 주세요. {LABEL} 는 아직 손에 들고 계세요."
        )
        if ask("준비됐으면 Enter → 팔이 '집는 자리' 로 내려가 집게를 벌리고 멈춰요") == "q":
            raise SystemExit

        def confirm():
            # 사람 손이 집게 근처에 있는 동안 팔은 움직이지 않음 (Enter 뒤에만 위로)
            print(f"\n  ▶ {PUT_HINT}, 손을 완전히 빼 주세요.")
            print("    (팔은 Enter 를 누를 때까지 움직이지 않아요)")
            return (
                ask("손을 뺐으면 Enter → 팔이 위로 올라가 기준을 잽니다 (물건은 건드리지 마세요)")
                != "q"
            )

        with eyes() as e:
            data = tg.record_ref(skills, e, args.obj, confirm=confirm)
        print(f"\n✓ 기준 저장 완료 (기준 픽셀 {data['ref_px'][0]:.0f}, {data['ref_px'][1]:.0f}).")
        # 12-11 사용자: '내려왔다 안 집고 올라가 재기만 하면 기준이 맞는지 모른다' → 리모컨을 그대로 둔 채 바로 집어서 확인
        print(
            f"\n[확인 집기] {LABEL} 는 건드리지 마세요. 그 자리 그대로 다시 재고 집어 봅니다 (잰 값이 0 근처 + 집기 성공이면 기준 OK)."
        )
        if ask("Enter = 확인 집기, q = 건너뛰기") != "q":
            ok, why, info = tg.grab(skills, args.obj, eyes_factory=eyes)
            off = info.get("offset_cm") or [0, 0]
            if ok:
                time.sleep(2.0)
                held = skills.still_holding("2초 뒤")
                preset = json.loads(
                    (tg.PRESET_DIR / f"{args.obj}.json").read_text(encoding="utf-8")
                )
                above, down = tg.poses(args.obj, off[0], off[1], preset)
                if held:
                    put_back(above, down)
                else:
                    skills.grip(arm_skills.OPEN)
                    ok, why = False, "dropped"
            near0 = info.get("offset_cm") is not None and max(abs(off[0]), abs(off[1])) <= 0.5
            if ok and near0:
                print(
                    "\n✓✓ 확인 집기 성공 + 잰 값 0 근처 → 기준 OK. 이제 6번(찾기만) · 5번(집기)으로 넘어가세요."
                )
            elif ok:
                print(
                    f"\n△ 집기는 됐지만 잰 값이 0 에서 {max(abs(off[0]), abs(off[1])):.1f}cm 떨어져요 → 이 화면을 Claude 에게 알려 주세요."
                )
            else:
                print(
                    f"\n✗ 확인 집기 실패 ({why}) → 기준이 맞지 않을 수 있어요. 이 화면을 Claude 에게 알려 주세요."
                )
    else:
        MODE = tg.grab_mode(args.obj, args.mode)
        print(
            f"\n집기 방식: {dict(none='A안 — 보정 없이 가르친 자세 그대로', coarse='15cm 에서 한 번 재기', servo='B안 — 가까이(7cm) 다시 보고 고친 뒤 내려가기')[MODE]}"
        )
        if MODE != "none" and not tg.available(args.obj):
            sys.exit(
                f"{LABEL}: 기준이 없어요 → 1번(기준 기록)이 '✓ 기준 저장 완료' 까지 끝나야 2번을 할 수 있어요"
            )
        wins = {}
        new = not CSV.exists()
        with CSV.open("a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, FIELDS)
            if new:
                w.writeheader()
            for n in range(1, args.repeat + 1):
                name, fwd, left = SPOTS[(n - 1) % len(SPOTS)]
                skills.fold()
                print(
                    f"\n━━━ {n}/{args.repeat} ━━━  이번 {'각도' if args.angles else '자리'}: '{name}'"
                    f" (앞 = 차에서 먼 쪽 · 왼 = 차 뒤에서 앞을 볼 때 왼쪽). 방향은 기준 때와 같게"
                )
                where = (
                    "원하는 자리 · 각도"
                    if args.look
                    else f"집는 자리 가운데(흰 테이프 가운데가 같은 곳)에 {name} 돌려서"
                    if args.angles
                    else f"'{name}' 테이프"
                )
                if ask(f"{LABEL} 를 {where}에 놓고 Enter") == "q":
                    break
                t0 = time.time()
                if args.look:  # 찾기만 (집지 않음)
                    off = tg.measure(skills, EYES, args.obj)
                    if off is None:
                        print(f"  ✗ 못 찾음 ({EYES.status})")
                    else:
                        print(
                            f"  ✓ 집는 점: 앞 {off[0]:+.1f} · 왼 {off[1]:+.1f}cm · 돌아감 {EYES.angle:+.1f}°  ({EYES.status})"
                        )
                    import cv2

                    shot = (
                        LOG_DIR
                        / f"{datetime.now():%m%d_%H%M%S}_{n:02d}_look_{'ok' if off else 'miss'}.jpg"
                    )
                    if EYES.last_frame is not None:
                        shot.write_bytes(
                            cv2.imencode(".jpg", EYES._draw(EYES.last_frame))[1].tobytes()
                        )
                        # 12-15: 그림 없는 원본도 저장 → 착각(충전기 등) 사진으로 무늬 찾기를 다시 시험할 수 있게
                        shot.with_name(shot.stem + "_raw.jpg").write_bytes(
                            cv2.imencode(".jpg", EYES.last_frame)[1].tobytes()
                        )
                    memo = input(
                        "  어떻게 놓았나요? (예: 가운데 0도 / 앞3 오른쪽으로 10도) > "
                    ).strip()
                    print(f"  메모: {memo}")
                    continue
                ok, why, info = tg.grab(skills, args.obj, eyes_factory=eyes, mode=MODE)
                print(
                    f"  → 프로그램 판정: {'성공' if ok else '실패'} {why} ({time.time() - t0:.0f}초)"
                )
                print(f"  (카메라: {EYES.status})")  # 무늬 찾은 장 수 · 점수
                if (
                    EYES.last_frame is not None
                ):  # 잴 때 본 사진 (무늬 네모 · 점 그린 것) → Claude 가 확인
                    import cv2

                    shot = (
                        LOG_DIR
                        / f"{datetime.now():%m%d_%H%M%S}_{n:02d}_{name}_{'ok' if ok else why}.jpg"
                    )
                    shot.write_bytes(cv2.imencode(".jpg", EYES._draw(EYES.last_frame))[1].tobytes())
                    shot.with_name(shot.stem + "_raw.jpg").write_bytes(
                        cv2.imencode(".jpg", EYES.last_frame)[1].tobytes()
                    )
                if ok:
                    time.sleep(2.0)  # 2초 들고 있기
                    held = skills.still_holding("2초 뒤")
                    off = info["offset_cm"] or [0, 0]
                    preset = json.loads(
                        (tg.PRESET_DIR / f"{args.obj}.json").read_text(encoding="utf-8")
                    )
                    above, down = tg.poses(args.obj, off[0], off[1], preset)
                    if held:
                        put_back(above, down)
                    else:
                        skills.grip(arm_skills.OPEN)
                        ok, why = False, "dropped"
                human = (
                    input("  사람이 보기에 '윗면 안 건드리고 + 들고 2초 유지' 성공? (y/n) > ")
                    .strip()
                    .lower()
                    == "y"
                )
                memo = f"[{MODE}] " + input("  메모 (없으면 Enter) > ").strip()
                wins.setdefault(name, []).append(human)
                off = info.get("offset_cm") or ["", ""]
                w.writerow(
                    {
                        "시각": datetime.now().strftime("%m-%d %H:%M:%S"),
                        "물건": args.obj,
                        "자리": name,
                        "놓은앞cm": fwd,
                        "놓은왼cm": left,
                        "잰앞cm": off[0],
                        "잰왼cm": off[1],
                        "프로그램": "성공" if ok else "실패",
                        "이유": why or info.get("fail_reason", ""),
                        "사람판정": "성공" if human else "실패",
                        "메모": memo,
                    }
                )
                f.flush()
        total = sum(sum(v) for v in wins.values())
        count = sum(len(v) for v in wins.values())
        print(f"\n결과: {total}/{count} 성공")
        for name, v in wins.items():
            print(f"  {name}: {sum(v)}/{len(v)}")
        print(f"기록: {CSV}")
except KeyboardInterrupt:
    print("\n멈춤 (Ctrl+C)")
except tg.TaughtGrabError as e:
    print(f"\n✗ {e}")
    if args.ref:
        print(
            "  → 기준이 저장되지 않았어요. 2번은 아직 못 해요. 이 화면을 Claude 에게 알려 주세요 (기록은 차에도 저장돼요)."
        )
finally:
    try:
        skills.grip(arm_skills.OPEN)
        skills.fold()
    except Exception as e:  # noqa: BLE001  접기 실패는 알리기만
        print(f"⚠ 접기 실패: {e}")
    if EYES is not None:
        EYES.__exit__(None, None, None)
