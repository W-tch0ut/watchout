"""4단계: 내 물체 학습용 사진 모으기 → dataset/images/<이름>/ 에 저장

    python scripts/07_collect_images.py my_cup                 창에서 Space = 한 장 저장, q = 끝
    python scripts/07_collect_images.py my_cup --auto 1        1초마다 자동 저장 (Pi 화면 없이도 됨)
    python scripts/07_collect_images.py my_cup --auto 1 --max 300
    python scripts/07_collect_images.py my_cup --car --auto 1   차량 깊이 카메라(ROS2)로 모으기 (Pi, 화면 없이)

잘 모으는 법: 200~500장. 물체를 돌려 가며, 거리 · 밝기 · 배경을 바꿔 가며.
실제로 쓸 카메라로 찍는 것이 가장 좋다: 손목 카메라(위에서 봄) + 차량 카메라(바닥 높이에서 옆으로 봄) 둘 다.
--car: 차 쪽에서 카메라만 켜 두면 됨 (ros2 launch peripherals depth_camera.launch.py). 파일 이름에 _car_ 가 붙음.
모은 다음: 이름표 달기(라벨링) → 학습 (README '학습' 참고)
"""

import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402

import config  # noqa: E402
from vision.camera import Camera  # noqa: E402
from vision.imgio import save_image  # noqa: E402  (한글 경로에서도 저장 · 읽기)

args = sys.argv[1:]
label = next((a for a in args if not a.startswith("--") and not a.replace(".", "").isdigit()), None)
if (
    not label or not label.replace("_", "").isalnum()
):  # 폴더 이름으로 쓸 수 있는 글자만 (../ 같은 것 막기)
    sys.exit("물체 이름을 영어·숫자·_ 로 주세요. 예) python scripts/07_collect_images.py my_cup")
auto = float(args[args.index("--auto") + 1]) if "--auto" in args else 0  # 자동 저장 간격(초)
limit = int(args[args.index("--max") + 1]) if "--max" in args else 500  # 최대 몇 장

out = config.DATASET_DIR / "images" / label
out.mkdir(parents=True, exist_ok=True)
count = len(list(out.glob("*.jpg")))  # 이미 모은 장 수부터 이어서
print(f"저장 위치: {out}  (지금 {count}장)")

use_car = "--car" in args
if use_car:  # 차량 깊이 카메라의 컬러 사진 (ROS2 로 받기만)
    from vision.depth_camera import Ros2DepthCamera

    cam = Ros2DepthCamera().start()
    tag = "car"
else:  # 손목(그리퍼) 카메라
    cam = Camera(config.CAMERA, config.CAMERA_SIZE).start()
    tag = "wrist"
last, last_saved_t = 0.0, None
try:
    while count < limit:
        frame, t = cam.latest()
        save = False
        if auto:
            save = time.time() - last >= auto
            time.sleep(0.02)
        else:
            view = frame.copy()
            cv2.putText(
                view,
                f"{label}: {count}  (Space=save, q=quit)",
                (10, 25),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 0),
                2,
            )
            cv2.imshow("collect", view)
            key = cv2.waitKey(30) & 0xFF
            if key == ord("q"):
                break
            save = key == ord(" ")
        if (
            save and t == last_saved_t
        ):  # 카메라에서 새 사진이 아직 안 옴 → 같은 사진 두 번 저장 안 함
            save = False
        if save:
            name = (
                out / f"{label}_{tag}_{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
            )  # 어느 카메라인지 이름에 남김
            if not save_image(name, frame) or not name.exists():  # 저장 실패를 조용히 넘기지 않음
                print(f"  ✗ 저장 실패: {name}")
                break
            count += 1
            last, last_saved_t = time.time(), t
            print(f"  {count}장  {name.name}")
except KeyboardInterrupt:
    pass
finally:
    cam.stop()
    cv2.destroyAllWindows()
    print(f"끝: {count}장 ({out})")
