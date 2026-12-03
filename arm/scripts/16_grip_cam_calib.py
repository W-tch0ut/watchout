"""손목(그리퍼) 카메라 보정 — 한 번만. 결과: data/grip_cam.json → 집기 직전 위치 맞춤에 쓰임.

    python scripts/16_grip_cam_calib.py cup              Pi (팔 포트 자동)
    python scripts/16_grip_cam_calib.py cup COM5         윈도우
    python scripts/16_grip_cam_calib.py any COM5         이름 상관없이 '가장 크게 보이는 물체' 로 (사람 제외)
                                                         → 위에서 본 컵을 'toilet' 처럼 잘못 불러도 보정은 됨
    python scripts/16_grip_cam_calib.py "sports ball" COM5 --conf 0.2   확신도 기준을 낮춤 (보정 때만)
    python scripts/16_grip_cam_calib.py color COM5       ★ 추천: AI 대신 '주황/빨강 색' 덩어리로 (주황 공 등)
        → 위에서 본 공을 AI 가 공 · 원반 · 오렌지로 오락가락 부름 (2026-11-30). 보정은 위치만 필요해서 색이 더 안정적

하는 일 (팔은 천천히, 바닥 근처에서만 2cm씩 움직임):
  ① 팔이 앞쪽 바닥으로 내려가 집게를 벌림 → 내가 물체(cup)를 집게 '정중앙' 에 놓음
  ② 팔이 6cm 위로 → 손목 카메라로 물체 위치를 봄 = '정중앙일 때 보이는 자리'
  ③ 앞 · 뒤 · 왼쪽 · 오른쪽으로 2cm 씩 옮기며 화면 속 물체가 얼마나 움직이나 잼
  ④ 저장 후, 일부러 2cm 비켜 두고 위치 맞춤이 되는지 시험
조건: 팔이 차 위에 있고 바닥이 평평할 것. 물체는 기본 모델이 아는 것(cup, bottle 등)이나 내 모델의 이름.
카메라가 흔들리면(나사 풀림 · 각도 바뀜) 다시 실행.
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
from vision.detector import Detector, load_my_labels, make_detector  # noqa: E402
from vision.grip_align import GripAligner, calib_file, solve_calibration  # noqa: E402

DELTA = 0.02  # 보정 때 옮기는 양 (2cm)
args = [a for a in sys.argv[1:] if not a.startswith("--")]
if not args:
    sys.exit(__doc__)
name = args[0]  # 보정에 쓸 물체 이름
port = arm_port(args[1] if len(args) > 1 else None)
X0, Z_OBJ = (
    config.PICK_DIST,
    -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT,
)  # 팔 정면, 바닥 물체 높이

if "--conf" in sys.argv:  # 위에서 본 물체는 확신도가 낮게 나와서 (예: 공 37%)
    config.CONFIDENCE = float(sys.argv[sys.argv.index("--conf") + 1])  # 이 프로그램 안에서만 바뀜
print("손목 카메라 · AI 준비 중...")
cam = Camera(config.CAMERA, config.CAMERA_SIZE).start()
CALIB_FILE = calib_file(name)  # 물건마다 따로 저장 (예: data/grip_cam_remote.json)
if name == "color":
    det = None  # 색으로 찾음 → AI 안 씀
elif config.MY_LABELS.exists() and name in load_my_labels():
    # 우리 물건 (컵 · 안경 · 휴대폰 · 리모컨) → 내 모델, CPU
    det = Detector(model_path=config.MY_MODEL_PT)
else:  # (Hailo 는 차 프로그램과 같이 쓰므로 여기서는 잡지 않음)
    det = make_detector()
EDGE = 4  # 화면 테두리에서 이 픽셀 안에 닿은 상자 = 집게 일부일 수 있음


def find_color(frame, min_area=1500):
    """주황 · 빨강 색 덩어리 중 가장 큰 것 → 인식 결과 모양 [{"name": "color", "box": ...}] (없으면 [])"""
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
    c = max(contours, key=cv2.contourArea)
    if cv2.contourArea(c) < min_area:  # 너무 작으면 물체가 아님
        return []
    x, y, w, h = cv2.boundingRect(c)
    H, W = frame.shape[:2]
    return [{"name": "color", "conf": 1.0, "box": (x, y, x + w, y + h), "area": w * h / (W * H)}]


def look():
    """가장 최근 사진 1장 인식. 'any' 면 사람만 빼고 모든 물체를 'any' 라는 이름으로 (보정은 위치만 필요)"""
    frame, _ = cam.latest()
    if name == "color":
        return find_color(frame)
    found = det.detect(frame)
    if name == "any":
        h, w = frame.shape[:2]
        inside = lambda b: b[0] > EDGE and b[1] > EDGE and b[2] < w - EDGE and b[3] < h - EDGE  # noqa: E731
        found = [dict(f, name="any") for f in found if f["name"] != "person" and inside(f["box"])]
    return found


def where(tries=8):
    """흔들림을 줄이려고 여러 번 보고 가운데 값 (픽셀)"""
    pts = []
    aligner = GripAligner(look, calib={"target_px": [0, 0], "J": [[1, 0], [0, 1]]})
    for _ in range(tries):
        p = aligner.find([name])
        if p:
            pts.append(p)
        time.sleep(0.1)
    if len(pts) < tries // 2:
        raise RuntimeError(
            f"손목 카메라에 '{name}' 이 잘 안 보입니다 ({len(pts)}/{tries}번). 조명 · 물체 확인"
        )
    pts.sort()
    u = sorted(p[0] for p in pts)[len(pts) // 2]
    v = sorted(p[1] for p in pts)[len(pts) // 2]
    return u, v


try:
    bot = Robot(port, speed=SLOW)
except RobotError as e:
    cam.stop()
    sys.exit(f"팔 연결 실패: {e}")
skills = ArmSkills(bot)
try:
    bot.torque(True)
    input(
        f"팔 앞쪽 바닥 {X0 * 100:.0f}cm 근처를 비우고, 사람은 팔에서 50cm 떨어진 뒤 Enter (Ctrl+C = 취소): "
    )
    skills.grip(OPEN)
    skills.reach((X0, 0.0, Z_OBJ + ABOVE), SLOW, "물체 자리 위")
    skills.reach((X0, 0.0, Z_OBJ), SLOW, "바닥 근처")
    input(f"① '{name}' 을 벌린 집게 사이 '정중앙' 에 놓고, 손을 뺀 뒤 Enter: ")
    skills.reach((X0, 0.0, Z_OBJ + ABOVE), SLOW, f"{ABOVE * 100:.0f}cm 위로")

    print("② 정중앙 위치 보기")
    pc = where()
    pts = {}
    for key, (dx, dy) in {
        "x+": (DELTA, 0),
        "x-": (-DELTA, 0),
        "y+": (0, DELTA),
        "y-": (0, -DELTA),
    }.items():
        skills.reach((X0 + dx, dy, Z_OBJ + ABOVE), SLOW, f"③ {key} 2cm")
        time.sleep(0.4)
        pts[key] = where()
        print(f"   {key}: 화면 ({pts[key][0]:.0f}, {pts[key][1]:.0f})")
    calib = solve_calibration(pc, pts["x+"], pts["x-"], pts["y+"], pts["y-"], DELTA)
    calib.update(
        {
            "object": name,
            "camera_rotate": config.CAMERA_ROTATE,
            "frame": list(cam.latest()[0].shape[1::-1]),
            "above": ABOVE,
            "made": time.strftime("%Y-%m-%d %H:%M"),
        }
    )
    CALIB_FILE.write_text(json.dumps(calib, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {CALIB_FILE}  (정중앙 = 화면 {pc[0]:.0f}, {pc[1]:.0f})")

    print("④ 시험: 일부러 (+2cm, -1.5cm) 비켜 둔 뒤 위치 맞춤")
    skills.aligner = GripAligner(look, calib=calib)
    skills.reach((X0 + 0.02, -0.015, Z_OBJ + ABOVE), SLOW, "비켜 두기")
    fixed = skills.align(X0 + 0.02, -0.015, Z_OBJ, [name])
    if fixed is None:
        print("✗ 시험 실패 → 물체가 그대로인지 확인하고 다시 실행")
    else:
        err = ((fixed[0] - X0) ** 2 + fixed[1] ** 2) ** 0.5 * 100
        print(
            f"{'✓' if err < 1.5 else '⚠'} 맞춘 위치가 정중앙에서 {err:.1f}cm  (1.5cm 안이면 좋음)"
        )
    skills.reach((X0, 0.0, Z_OBJ + ABOVE + 0.04), SLOW, "위로 비킴")
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에 유지)")
except (RobotError, RuntimeError, ValueError) as e:
    bot.stop()
    print("✗", e)
finally:
    bot.close()
    cam.stop()
    if hasattr(det, "close"):
        det.close()
