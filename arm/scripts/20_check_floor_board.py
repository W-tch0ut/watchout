"""바닥 정확도 확인 (체스판): 근접 모드로 바닥의 체스판을 보고, 칸 크기 · 위치를 cm 로 계산해 맞는지 본다.

    python scripts/20_check_floor_board.py --move      근접 자세로 가서 확인 → 끝나면 기본 자세로 접기
    python scripts/20_check_floor_board.py --here      팔은 그대로 (이미 근접 자세일 때)

준비: 인쇄한 체스판을 팔 앞 바닥(또는 차가 놓인 책상 면)에 평평하게, 글씨가 차 쪽으로 오게 놓기
      (18_near_view.py 로 본 '보이는 바닥' 구역 안: 팔 받침 앞 약 15~35cm)
읽는 법:
  칸 크기   25.0mm 에 가까울수록 좋음 (±1mm = 4% 안이면 충분)
            크게 나옴 → 카메라를 실제보다 '높게' 계산 중 (ARM_BASE_HEIGHT 가 실제보다 큼 · 렌즈값 확인)
            작게 나옴 → 카메라를 실제보다 '낮게' 계산 중
  가로 · 세로 칸 차이  크면 카메라 기울기(손목 카메라 위치 · 각도) 가 틀림
  체스판 가운데 위치  자로 잰 값(팔 받침 가운데 → 체스판 가운데) 과 비교 → 2cm 안이면 좋음
팔은 --move 일 때만 움직인다.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import config  # noqa: E402
from arm_ik import TICKS_PER_DEG  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills, safest_fold_order  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from vision.camera import Camera  # noqa: E402
from vision.imgio import save_image  # noqa: E402  (한글 경로에서도 저장 · 읽기)
from vision.near_view import WristCam, near_pose_goals  # noqa: E402

PATTERN, SQUARE_MM = (9, 6), 25.0
move = "--move" in sys.argv
if not move and "--here" not in sys.argv:
    sys.exit(__doc__)

try:
    bot = Robot(arm_port(), speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")
cam_model = WristCam()
camera = None
try:
    bot.torque(True)
    skills = ArmSkills(bot)
    if move:
        input("팔 주변을 비우고, 체스판을 팔 앞 바닥에 놓았으면 Enter: ")
        goals = near_pose_goals()
        order, _ = safest_fold_order(bot.positions(), goals)
        for i, group in enumerate(order, 1):
            skills._move({s: goals[s] for s in group}, f"근접 자세 {i}/{len(order)}", SLOW)
        time.sleep(1.0)
    q = np.array(
        [(bot.positions()[s] - 2048) / TICKS_PER_DEG for s in range(1, 6)]
    )  # 실제 각도로 계산

    camera = Camera(config.CAMERA, config.CAMERA_SIZE).start()
    floor_pts = None
    for _ in range(30):  # 최대 3초 동안 체스판 찾기
        frame, _t = camera.latest()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        ok, corners = cv2.findChessboardCorners(
            gray, PATTERN, cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE
        )
        if ok:
            corners = cv2.cornerSubPix(
                gray,
                corners,
                (11, 11),
                (-1, -1),
                (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001),
            )
            pts = [cam_model.pixel_to_floor(u, v, q) for u, v in corners.reshape(-1, 2)]
            if all(p is not None for p in pts):
                floor_pts = np.array(pts).reshape(PATTERN[1], PATTERN[0], 2) * 1000  # mm, [행][열]
                cv2.drawChessboardCorners(frame, PATTERN, corners, ok)
                save_image(config.DATA_DIR / "floor_board_check.jpg", frame)
                break
        time.sleep(0.1)
    if floor_pts is None:
        sys.exit(
            "체스판을 못 찾았습니다 — 전체가 화면 안에 들어오게, 빛 반사 없이 놓아 주세요 (18_near_view.py 의 보이는 구역)"
        )

    along = np.linalg.norm(np.diff(floor_pts, axis=1), axis=2)  # 같은 행에서 옆 칸까지
    across = np.linalg.norm(np.diff(floor_pts, axis=0), axis=2)  # 같은 열에서 옆 칸까지
    a, c = along.mean(), across.mean()
    mean_sq = (a + c) / 2
    center = floor_pts.reshape(-1, 2).mean(axis=0) / 10  # cm
    err = (mean_sq - SQUARE_MM) / SQUARE_MM * 100
    print(f"\n칸 크기 (계산): 평균 {mean_sq:.1f}mm  (정답 25.0mm, 차이 {err:+.1f}%)")
    print(f"  한 방향 {a:.1f}mm · 다른 방향 {c:.1f}mm  (차이 {abs(a - c):.1f}mm)")
    print(f"  칸마다 흔들림 ±{np.concatenate([along.ravel(), across.ravel()]).std():.1f}mm")
    print(
        f"체스판 가운데 (팔 받침 기준): 앞 {center[0]:.1f}cm, {'왼쪽' if center[1] >= 0 else '오른쪽'} {abs(center[1]):.1f}cm"
        "  ← 자로 잰 값과 비교"
    )
    if abs(err) <= 4 and abs(a - c) <= 1.5:
        print("\n✓ 좋음: 근접 모드의 바닥 위치 계산을 믿어도 됩니다")
    else:
        if err > 4:
            print(
                "\n✗ 칸이 크게 나옴 → 카메라를 실제보다 높게 계산 중: ARM_BASE_HEIGHT 를 줄이거나 렌즈 보정(17) 확인"
            )
        elif err < -4:
            print(
                "\n✗ 칸이 작게 나옴 → 카메라를 실제보다 낮게 계산 중: ARM_BASE_HEIGHT 를 늘리거나 렌즈 보정(17) 확인"
            )
        if abs(a - c) > 1.5:
            print(
                "✗ 두 방향 칸 크기가 다름 → 카메라 기울기가 틀림: 손목 카메라 위치(WRIST_CAM_*) 실측 확인"
            )
    print("사진:", config.DATA_DIR / "floor_board_check.jpg")
    if move:
        skills.fold()
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤")
finally:
    if camera:
        camera.stop()
    bot.close()
