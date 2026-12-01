"""라즈베리파이용으로 AI 모델을 빠른 형식(NCNN)으로 바꾸기. Pi 에서 한 번 실행.

    python3 scripts/09_export_for_pi.py                       기본 모델(config.MODEL_NAME, 기본 yolov8s.pt)
    python3 scripts/09_export_for_pi.py models/my_best.pt     내가 학습한 모델

결과: models/yolov8s_ncnn_model/ 폴더 → config.py 가 Pi 에서 자동으로 이것을 씀
(Pi 5 CPU 에서 .pt 보다 보통 2~4배 빠름)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ultralytics import YOLO  # noqa: E402

import config  # noqa: E402

src = Path(sys.argv[1]) if len(sys.argv) > 1 else config.MODEL_PT
print("바꾸는 중:", src)
out = YOLO(str(src)).export(format="ncnn", imgsz=config.IMG_SIZE)
print("완료:", out)
