"""3단계: 카메라로 사람 · 물체 인식해 보기 (팔은 안 움직임)

    python scripts/06_camera_detect.py                 창에 상자 그려서 보기 (q 로 끝)
    python scripts/06_camera_detect.py --headless      화면 없는 Pi: 글자로만 출력 (Ctrl+C 로 끝)
    python scripts/06_camera_detect.py --car --headless   차량 깊이 카메라(ROS2)로: 무엇인지 + 몇 m 인지

사람 = 빨간 상자, 물체 = 초록 상자. 사람이 보이면 'PERSON - ARM STOP' 표시.
--car: 학습 없이 기본 모델이 차 카메라에서 사람 · 컵 등을 잘 찾는지 먼저 확인할 때 (차 쪽에서 카메라를 켜 둬야 함)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from vision.detector import draw, person_danger  # noqa: E402
from vision.watcher import Watcher  # noqa: E402

headless = "--headless" in sys.argv
use_car = "--car" in sys.argv
loc = None
if use_car:
    from vision.depth_camera import Ros2DepthCamera  # noqa: E402
    from vision.locate import DepthLocator  # noqa: E402

    print(
        f"카메라: 차량 깊이 카메라 ({config.DEPTH_RGB_TOPIC}, ROS_DOMAIN_ID={config.ROS_DOMAIN_ID})"
    )
    cam = Ros2DepthCamera()
    loc = DepthLocator(cam)
    w = Watcher(camera=cam)
else:
    print(f"카메라: {config.CAMERA}")
    w = Watcher()
print("준비 중... (어떤 인식기를 쓰는지 아래에 표시)")
w.start()


def label(f):
    """'cup 0.91 1.23m' 처럼: 이름 · 확신도 · (차 카메라면) 차에서 거리"""
    text = f"{f['name']} {f['conf']:.2f}"
    if loc is not None:
        xy = loc.car_xy(f)
        text += f" {(xy[0] ** 2 + xy[1] ** 2) ** 0.5:.2f}m" if xy else " ?m"
    return text


try:
    last_print = 0
    while True:
        if w.frame is None:
            time.sleep(0.05)
            continue
        if headless:
            if time.time() - last_print > 1:  # 1초에 한 번 출력
                names = ", ".join(label(f) for f in w.found) or "없음"
                print(f"[{w.reason()}] {w.fps:4.1f}회/초  보이는 것: {names}")
                last_print = time.time()
            time.sleep(0.05)
        else:
            import cv2

            img = draw(w.frame.copy(), w.found, person_danger(w.found))
            if loc is not None:  # 차 카메라: 상자 아래에 거리 표시
                for f in w.found:
                    cv2.putText(
                        img,
                        label(f).split()[-1],
                        (int(f["box"][0]), int(f["box"][3]) + 15),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (255, 255, 0),
                        2,
                    )
            cv2.putText(
                img,
                f"{w.fps:.1f} fps",
                (10, img.shape[0] - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 0),
                1,
            )
            cv2.imshow("mobile_arm detect (q = quit)", img)
            if cv2.waitKey(30) & 0xFF == ord("q"):
                break
except KeyboardInterrupt:
    pass
finally:
    w.stop()
    if not headless:
        import cv2

        cv2.destroyAllWindows()
