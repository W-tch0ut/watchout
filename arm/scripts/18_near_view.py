"""근접 모드: 손목을 숙여 차 앞 바닥을 내려다보고, 보이는 물체의 위치(cm)를 계산한다.

    python scripts/18_near_view.py                  계산만 (안 움직임): 근접 자세 · 보이는 바닥 구역
    python scripts/18_near_view.py --move           실물: 근접 자세로 → 인식 → 위치 출력 → 기본 자세로 접기
    python scripts/18_near_view.py --move --stay    인식 뒤 근접 자세 그대로 두기

결과 사진: data/near_view_last.jpg (상자 + 바닥 위치 cm)
위치 기준 (팔 받침 기준 cm): 앞 = 팔 앞쪽, 왼쪽 = 차 기준 왼쪽 (+) / 오른쪽 (-)
⚠ 정확도는 ① 체스판 렌즈 보정(17) ② 카메라 위치 실측(config WRIST_CAM_*) ③ 팔 받침 높이 실측 뒤에 믿을 것
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402

import config  # noqa: E402
from arm_ik import TICKS_PER_DEG  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_skills import SLOW, ArmSkills, safest_fold_order  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from vision.imgio import save_image  # noqa: E402  (한글 경로에서도 저장 · 읽기)
from vision.near_view import WristCam, near_pose_deg, near_pose_goals  # noqa: E402

move = "--move" in sys.argv
cam = WristCam()
q = near_pose_deg()
goals = near_pose_goals()
if q is None:
    sys.exit("근접 자세를 못 찾았습니다 (관절 범위 · 설정 확인)")
pos, _ = cam.pose(q)
print(
    f"근접 자세(설계도 각도): 베이스 {q[0]:.0f}°  어깨 {q[1]:.0f}°  팔꿈치 {q[2]:.0f}°  손목 {q[3]:.0f}°"
)
print(
    f"카메라: 바닥에서 {(pos[2] + config.ARM_BASE_HEIGHT) * 100:.0f}cm 위, 아래로 65° "
    f"(렌즈 값: {'체스판 보정' if cam.calibrated else '대략값 — 17_cam_intrinsics.py 로 보정 권장'})"
)
fp = cam.footprint(q)
print("보이는 바닥 (팔 앞 cm, 왼쪽 cm):", "  ".join(f"{k} {v}" for k, v in fp.items()))
if not move:
    print("\n계산만 했습니다. 실제로 하려면 --move (팔 주변 50cm 비우기)")
    sys.exit(0)

try:
    bot = Robot(arm_port(), speed=SLOW)
except RobotError as e:
    sys.exit(f"연결 실패: {e}")

from vision.camera import Camera  # noqa: E402
from vision.detector import draw, make_detector  # noqa: E402

camera = None
try:
    if "--yes" not in sys.argv:
        input("팔 주변 50cm 를 비웠으면 Enter (Ctrl+C = 취소): ")
    bot.torque(True)
    skills = ArmSkills(bot)
    order, lowest = safest_fold_order(bot.positions(), goals)  # 차체에 안 닿는 순서
    for i, group in enumerate(order, 1):
        skills._move({s: goals[s] for s in group}, f"근접 자세 {i}/{len(order)}", SLOW)
    time.sleep(1.0)  # 흔들림이 멎을 때까지

    camera = Camera(config.CAMERA, config.CAMERA_SIZE).start()
    det = make_detector()
    q_now = np.array(
        [(bot.positions()[s] - 2048) / TICKS_PER_DEG for s in range(1, 6)]
    )  # 실제 도착한 각도로 계산
    seen = {}
    for _ in range(8):  # 여러 장 보고 평균 (흔들림 줄이기)
        frame, _t = camera.latest()
        for d in det.detect(frame):
            if d["name"] == "person" or cam.masked(d):
                continue
            x1, y1, x2, y2 = d["box"]
            xy = cam.pixel_to_floor(
                (x1 + x2) / 2, y2 - 0.15 * (y2 - y1), q_now
            )  # 물체 아래쪽 (바닥 닿는 곳)
            if xy:
                seen.setdefault(d["name"], []).append(xy)
        time.sleep(0.1)
    if seen:
        print("\n보이는 물체 (팔 받침 기준):")
        for name, pts in seen.items():
            x, y = np.mean(pts, axis=0) * 100
            print(
                f"  {name:12s} 앞 {x:5.1f}cm  {'왼쪽' if y >= 0 else '오른쪽'} {abs(y):4.1f}cm   ({len(pts)}번 봄)"
            )
    else:
        print("\n바닥에 보이는 물체가 없습니다 (사람 · 그리퍼에 가린 곳 제외)")
    img = draw(frame.copy(), det.detect(frame))
    out = config.DATA_DIR / "near_view_last.jpg"
    save_image(out, img)
    print("사진:", out)

    if "--stay" not in sys.argv:
        skills.fold()  # 기본 자세로 (앞 보기)
except KeyboardInterrupt:
    bot.stop()
    print("\n멈춤 (그 자리에서 유지)")
finally:
    if camera:
        camera.stop()
    bot.close()
