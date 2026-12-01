"""손목 카메라 렌즈 보정 (체스판) → data/wrist_cam_intrinsics.json

    python scripts/17_cam_intrinsics.py               화면 없는 Pi: 체스판이 보이면 자동으로 찍음 (20장)
    python scripts/17_cam_intrinsics.py --count 25    몇 장 찍을지

준비: print/checkerboard_A4_9x6_25mm.pdf 를 '실제 크기(100%)' 로 인쇄 → 단단한 판에 평평하게 붙이기
      (아래 50mm 눈금자를 자로 재서 정확히 50mm 인지 확인)
찍는 법: 카메라 앞 30~80cm 에서 체스판을 들고 천천히
  · 화면 가운데 · 네 모서리 쪽으로 옮겨 가며   · 앞뒤로 기울이고 좌우로 기울여 가며   · 가깝게 / 멀게
  체스판이 보이고, 앞에 찍은 것과 충분히 다른 자리면 자동으로 한 장 저장 (터미널에 표시)
결과: 오차(RMS) 가 0.5 픽셀 안팎이면 좋음, 1 넘으면 다시
팔은 움직이지 않는다 (카메라만 씀)
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import config  # noqa: E402
from vision.camera import Camera  # noqa: E402
from vision.imgio import load_image, save_image  # noqa: E402  (한글 경로에서도 저장 · 읽기)

PATTERN = (9, 6)  # 안쪽 꼭짓점 수
SQUARE = 0.025  # 칸 크기 (m)
count = int(sys.argv[sys.argv.index("--count") + 1]) if "--count" in sys.argv else 20

objp = np.zeros((PATTERN[0] * PATTERN[1], 3), np.float32)
objp[:, :2] = np.mgrid[0 : PATTERN[0], 0 : PATTERN[1]].T.reshape(-1, 2) * SQUARE

cam = Camera(config.CAMERA, config.CAMERA_SIZE).start()  # 돌린 화면 그대로 (근접 모드와 같은 화면)
obj_pts, img_pts, centers = [], [], []
size = None
save_dir = config.DATA_DIR / "intrinsics_shots"
save_dir.mkdir(parents=True, exist_ok=True)
print(f"체스판을 카메라 앞에서 천천히 움직이세요. {count}장 모으면 끝 (Ctrl+C = 그만)")
try:
    last_note = 0
    while len(obj_pts) < count:
        frame, _ = cam.latest()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        size = gray.shape[::-1]
        ok, corners = cv2.findChessboardCorners(
            gray, PATTERN, cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE
        )
        if not ok:
            if time.time() - last_note > 3:
                print("  … 체스판이 안 보임 (전체가 화면 안에 들어오게)")
                last_note = time.time()
            time.sleep(0.1)
            continue
        corners = cv2.cornerSubPix(
            gray,
            corners,
            (11, 11),
            (-1, -1),
            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001),
        )
        c = corners.reshape(-1, 2)
        center, span = c.mean(axis=0), np.linalg.norm(c[0] - c[-1])
        # 앞에 찍은 것과 자리 · 크기가 충분히 달라야 저장 (같은 사진만 잔뜩 모이지 않게)
        if any(np.linalg.norm(center - pc) < 40 and abs(span - ps) < 30 for pc, ps in centers):
            time.sleep(0.1)
            continue
        obj_pts.append(objp)
        img_pts.append(corners)
        centers.append((center, span))
        save_image(save_dir / f"shot_{len(obj_pts):02d}.jpg", frame)
        print(f"  📸 {len(obj_pts)}/{count}  (화면 위치 {center.round(0)}, 크기 {span:.0f}px)")
        time.sleep(0.5)
except KeyboardInterrupt:
    print("\n그만 — 지금까지 모은 것으로 계산")
finally:
    cam.stop()

if len(obj_pts) < 8:
    sys.exit(f"{len(obj_pts)}장뿐이라 계산하지 않습니다 (8장 이상 필요)")
rms, K, dist, _, _ = cv2.calibrateCamera(obj_pts, img_pts, size, None, None)
print(
    f"\n오차(RMS) {rms:.2f} 픽셀  {'좋음' if rms < 0.6 else ('보통' if rms < 1.0 else '다시 찍기 권장')}"
)
print(
    "초점거리(픽셀):",
    K[0, 0].round(1),
    K[1, 1].round(1),
    " 가운데:",
    K[0, 2].round(1),
    K[1, 2].round(1),
)
print(f"가로 시야각 약 {np.degrees(2 * np.arctan(size[0] / 2 / K[0, 0])):.0f}°")
out = config.WRIST_CAM_INTRINSICS
out.write_text(
    json.dumps(
        {
            "K": K.tolist(),
            "dist": dist.ravel().tolist(),
            "size": list(size),
            "rms": rms,
            "shots": len(obj_pts),
            "rotate": config.CAMERA_ROTATE,
            "savedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
        indent=2,
    ),
    encoding="utf-8",
)
print("저장:", out)

# 눈으로 확인용: 첫 사진의 '원래' 와 '휘어짐 편 것' 을 나란히 저장 → 체스판 선이 곧게 펴졌으면 좋음
first = load_image(save_dir / "shot_01.jpg")
if first is not None:
    fixed = cv2.undistort(first, K, dist)
    save_image(config.DATA_DIR / "intrinsics_check.jpg", np.hstack([first, fixed]))
    print("확인 사진 (왼쪽 원래 · 오른쪽 편 것):", config.DATA_DIR / "intrinsics_check.jpg")
