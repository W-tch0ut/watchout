"""손목 카메라로 위치를 맞춰 '집기 → 들기 → 내려놓기' 시험 (차 바로 앞 바닥).

    python scripts/26_wrist_grab_test.py               점검만 (안 움직임): 손목 카메라 사진 1장 + 주황색 보이나
    python scripts/26_wrist_grab_test.py --move        실물: 집기 시험 (확인 Enter)
    python scripts/26_wrist_grab_test.py --move --yes  확인 없이 (원격 실행용)
    python scripts/26_wrist_grab_test.py --move --repeat 10 --note 패드없음
        → 10번 시험하고 성공 횟수 (목표 #40: 10번 중 7번 이상). 회차마다 물체를 같은 자리에 두고 Enter
          기록은 data/grab_trials.csv (회차 · 결과 · 그리퍼% · 모터힘), 사진은 data/wrist_grab_NN.jpg

준비: 주황/빨강 물체(주황 공 등)를 팔 받침 앞 약 24cm(config.PICK_DIST) 바닥, 팔 정면에 둔다.
      몇 cm 어긋나도 손목 카메라가 고쳐 줌 (최대 6cm). 사람은 팔에서 50cm 떨어지기.
하는 일: ① 집게 벌리고 물체 위 6cm 로 ② 손목 카메라로 위치 맞춤 (16 의 보정값 data/grip_cam.json)
         ③ 내려가서 집기 → 들어 올려 잡혔나 확인 ④ 제자리에 내려놓기 ⑤ 기본 자세로 접기
인식은 AI 대신 '주황/빨강 색' (16 보정도 색으로 했음, 위에서 본 물체를 AI 가 잘못 부르는 문제 때문).
멈추기: Ctrl+C (그 자리에서 멈춤)
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import ABOVE, OPEN, SLOW, ArmSkills  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from vision.camera import Camera  # noqa: E402
from vision.grip_align import GripAligner, calib_file  # noqa: E402
from vision.imgio import save_image  # noqa: E402  (한글 경로에서도 저장)

move = "--move" in sys.argv
X0, Z_OBJ = (
    config.PICK_DIST,
    -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT,
)  # 팔 정면 24cm, 바닥 물체 잡는 높이
DOWN_CM = 0.0  # --down 1.5 = 잡는 높이를 1.5cm 더 낮게 (시험용 조정)
if "--down" in sys.argv:
    DOWN_CM = float(sys.argv[sys.argv.index("--down") + 1])
    if not 0 <= DOWN_CM <= 2.5:  # 너무 낮추면 집게가 바닥을 누름 → 최대 2.5cm
        sys.exit("--down 은 0 ~ 2.5 (cm) 사이로")
    Z_OBJ -= DOWN_CM / 100
    print(
        f"잡는 높이: 바닥에서 약 {(config.GRASP_HEIGHT * 100 - DOWN_CM):.1f}cm (기본보다 {DOWN_CM}cm 낮게)"
    )
NAME = "color"  # 16 보정 때 쓴 이름과 같아야 함
# --target remote = 색 대신 내 모델로 리모컨 찾기 (16 을 같은 이름으로 먼저 보정: grip_cam_remote.json)
if "--target" in sys.argv:
    NAME = sys.argv[sys.argv.index("--target") + 1]
CALIB = calib_file(NAME)


def find_color(frame, min_area=1500):
    """주황 · 빨강 색 덩어리 중 가장 큰 것 → [{"name": "color", "box": ...}] (없으면 [])  — 16 과 같은 기준"""
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)  # 색을 '색상 · 진하기 · 밝기' 로
    if "--blue" in sys.argv:  # 파란 물체 (파란 스펀지 공 등)
        mask = cv2.inRange(hsv, (95, 120, 50), (130, 255, 255))  # 색상 95~130 = 파랑
    else:  # 기본: 주황 · 빨강
        mask = cv2.inRange(hsv, (0, 120, 80), (22, 255, 255)) | cv2.inRange(
            hsv, (165, 120, 80), (180, 255, 255)
        )
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))  # 작은 점(잡음) 지우기
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    c = max(contours, key=cv2.contourArea)  # 가장 큰 덩어리 하나만
    if cv2.contourArea(c) < min_area:  # 너무 작으면 물체가 아님
        return []
    x, y, w, h = cv2.boundingRect(c)
    H, W = frame.shape[:2]
    return [{"name": NAME, "conf": 1.0, "box": (x, y, x + w, y + h), "area": w * h / (W * H)}]


print(f"손목 카메라 켜는 중... ({config.CAMERA})")
cam = Camera(config.CAMERA, config.CAMERA_SIZE).start()
if NAME == "color":
    find = find_color  # 주황/빨강 색 덩어리
else:
    from vision.detector import Detector  # noqa: E402  내 모델 (CPU, 사진 한 장 약 0.3초)

    _det = Detector(model_path=config.MY_MODEL_PT)
    if NAME not in _det.names:
        cam.stop()
        sys.exit(f"내 모델은 '{NAME}' 을 모릅니다. 아는 것: {_det.names}")
    find = _det.detect  # 찾은 것 중 NAME 만 위치 맞춤이 고름
look = lambda: find(cam.latest()[0])  # noqa: E731  가장 최근 사진에서 찾기

if not move:  # ── 점검만: 사진 1장 저장 ──
    time.sleep(1.0)  # 카메라가 밝기를 맞출 시간
    frame, _ = cam.latest()
    hits = [h for h in find(frame) if h["name"] == NAME]
    out = config.DATA_DIR / "wrist_grab_check.jpg"
    save_image(out, frame)
    cam.stop()
    print(f"사진 크기 {frame.shape[1]}×{frame.shape[0]}, 저장: {out}")
    print(
        f"{NAME}:",
        f"보임 (화면 {hits[0]['box']})"
        if hits
        else "안 보임 (기본 자세에서는 앞을 보므로 정상일 수 있음)",
    )
    print(
        "보정 파일:",
        CALIB.name,
        "있음" if CALIB.exists() else f"없음 → 16_grip_cam_calib.py {NAME} 먼저",
    )
    print("\n점검만 했습니다. 실제로 하려면 --move")
    sys.exit(0)

aligner = GripAligner(
    look, calib=json.loads(CALIB.read_text(encoding="utf-8")) if CALIB.exists() else None
)
if not aligner.ready:
    cam.stop()
    sys.exit(f"손목 카메라 보정({CALIB.name})이 없습니다 → 16_grip_cam_calib.py {NAME} 먼저")

try:
    bot = Robot(arm_port(), speed=SLOW)
except RobotError as e:
    cam.stop()
    sys.exit(f"팔 연결 실패: {e}")
skills = ArmSkills(bot, aligner=aligner)
REPEAT = (
    int(sys.argv[sys.argv.index("--repeat") + 1]) if "--repeat" in sys.argv else 1
)  # --repeat 10 = 10번 시험
NOTE = (
    sys.argv[sys.argv.index("--note") + 1] if "--note" in sys.argv else ""
)  # 기록용 메모 (예: 패드없음)
TRIALS = config.DATA_DIR / "grab_trials.csv"  # 시험마다 한 줄씩 쌓이는 기록 (엑셀로 열림)
HEADER = "시각,회차,결과,그리퍼%,모터힘,걸린초,낮춤cm,메모,보는높이cm,맞춤cm,실패이유"


def write_trial(values):
    """기록 파일에 한 줄 더하기. 예전 파일(맞춤cm·실패이유 칸 없음)이면 제목 줄만 새로 바꾼다 (예전 줄은 그대로)"""
    if TRIALS.exists():
        lines = TRIALS.read_text(encoding="utf-8-sig").splitlines()
        if lines and lines[0] != HEADER:
            TRIALS.write_text("\n".join([HEADER] + lines[1:]) + "\n", encoding="utf-8-sig")
    else:
        TRIALS.write_text(HEADER + "\n", encoding="utf-8-sig")  # utf-8-sig = 엑셀에서 한글 안 깨짐
    cells = [
        "" if v is None else str(v).replace(",", " ") for v in values
    ]  # 쉼표는 칸이 밀리므로 빈칸으로
    with open(TRIALS, "a", encoding="utf-8") as f:  # 이어 쓸 때는 BOM(파일 맨 앞 표시) 없이
        f.write(",".join(cells) + "\n")


wins = done = 0
try:
    if "--yes" not in sys.argv:
        input(
            f"{'주황 물체' if NAME == 'color' else NAME}를 팔 앞 {X0 * 100:.0f}cm 바닥에 두고, 팔 주변 50cm 를 비운 뒤 Enter (Ctrl+C = 취소): "
        )
    bot.torque(True)  # 지금 위치에서 잠금 (튀지 않음)
    for n in range(1, REPEAT + 1):
        if n > 1:  # 두 번째부터는 물건을 같은 자리에 다시 놓았는지 확인
            if (
                input(f"\n[{n}/{REPEAT}] 물체를 표시한 자리에 다시 두고 Enter (q = 그만): ")
                .strip()
                .lower()
                == "q"
            ):
                break
        t0 = time.time()
        ok = skills.pick_at(
            (X0, 0.0, Z_OBJ), names=[NAME]
        )  # 벌리기 → 위 6cm → 위치 맞춤 → 내려가 집기 → 들기
        pct, load = bot.gripper_percent(), bot.gripper_load()  # 들어 올린 상태의 그리퍼 (기록용)
        shot = (
            config.DATA_DIR / f"wrist_grab_{n:02d}.jpg"
        )  # 들어 올린 자리에서 본 사진 → 실패 원인 찾기용
        save_image(shot, cam.latest()[0])
        print("  사진:", shot)
        if ok:
            print("  → 2초 들고 있기")
            time.sleep(2.0)
            x, y = X0, 0.0  # 처음 자리에 내려놓기 (바닥이라 몇 cm 차이는 괜찮음)
            skills.reach((x, y, Z_OBJ), SLOW, "내려놓기")  # 집었던 높이로 다시 내려가서
            skills.grip(OPEN)  # 놓기
            skills.reach((x, y, Z_OBJ + ABOVE), SLOW, "위로 비킴")
        skills.fold()  # 기본 자세 (접기)
        done += 1
        wins += ok
        sec = time.time() - t0
        write_trial(
            [
                time.strftime("%Y-%m-%d %H:%M:%S"),
                n,
                "성공" if ok else "실패",
                pct,
                load,
                f"{sec:.0f}",
                DOWN_CM,
                NOTE,
                round(ABOVE * 100, 1),
                skills.align_cm,
                skills.fail_reason,
            ]
        )
        why = "" if ok else f" — {skills.fail_reason or '이유 모름'}"
        print(
            f"\n[{n}/{REPEAT}] 결과: {'✓ 집기 성공' if ok else '✗ 집기 실패'}{why}  ({sec:.0f}초) · 지금까지 {wins}/{done}"
        )
    if done:
        goal = "✓ 목표 달성" if wins >= 0.7 * done else "✗ 목표(70%) 미달"
        print(f"\n━━ 합계: {done}번 중 {wins}번 성공 ({wins / done:.0%}) → {goal} · 기록 {TRIALS}")
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에서 유지)")
except RobotError as e:
    bot.stop()
    print(f"\n팔 오류로 멈춤: {e}")
finally:
    cam.stop()
    bot.close()
