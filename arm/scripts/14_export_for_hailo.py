"""내 모델을 Hailo 용으로 바꿀 준비 (이 PC 에서 할 수 있는 부분까지).

    python scripts/14_export_for_hailo.py                    models/my_best.pt (13 의 결과)
    python scripts/14_export_for_hailo.py models/other.pt    다른 모델

.pt 는 Hailo 칩이 바로 못 읽는다. 순서:  .pt → ONNX(중간 형식) → .hef(Hailo 전용)
  ① 여기(PC): ONNX 만들기 + 보정용 사진 모으기 + 이름 목록 → models/hailo_export/ 한 폴더에
  ② x86 리눅스 PC(또는 WSL2): Hailo Dataflow Compiler 로 compile_hef.sh 실행 → my_best.hef
  ③ my_best.hef 를 models/ 에 넣으면 자동차 Pi 에서 사람 모델과 '함께' Hailo 로 돈다

보정용 사진: Hailo 는 계산을 가볍게(8비트) 바꾸는데, 이때 '실제로 볼 사진' 으로 기준을 잡는다.
그래서 학습 사진 중 일부를 같이 넣는다 (많을수록 정확, 보통 64~1024장).
"""

import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

CALIB_MAX = 300  # 보정용 사진 최대 장 수
src = Path(sys.argv[1]) if len(sys.argv) > 1 else config.MY_MODEL_PT
if not src.exists():
    sys.exit(f"모델 없음: {src}  → 먼저 python scripts/13_train.py")
if not config.MY_LABELS.exists():
    sys.exit(f"이름 목록 없음: {config.MY_LABELS}  → 13_train.py 가 함께 만듦")
info = json.loads(config.MY_LABELS.read_text(encoding="utf-8"))
names, arch, imgsz = info["names"], info.get("arch", config.MY_BASE_NAME), info.get("imgsz", 640)
# 이름 맞추기: ultralytics 는 'yolo11s', Hailo 변환 도구(Model Zoo)는 'yolov11s' 라고 부름
if arch.startswith("yolov8"):
    hailo_arch = arch
elif arch.startswith("yolo11"):
    hailo_arch = arch.replace("yolo11", "yolov11")
else:
    sys.exit(f"이 모델은 {arch} 입니다. Hailo 변환은 YOLOv8 · YOLO11 만 준비돼 있습니다")

out = config.MODELS_DIR / "hailo_export"
out.mkdir(parents=True, exist_ok=True)

# ── ① ONNX 만들기 ────────────────────────────────────────────────────
from ultralytics import YOLO  # noqa: E402

print(f"ONNX 만드는 중: {src.name}  (모델 {arch}, 사진 {imgsz})")
onnx_path = Path(
    YOLO(str(src)).export(format="onnx", imgsz=imgsz, opset=11, simplify=False, dynamic=False)
)
shutil.move(str(onnx_path), out / "my_best.onnx")  # opset 11 = Hailo 변환기가 잘 읽는 형식

# ── ② 보정용 사진 (학습 사진 중 골고루 뽑기) ─────────────────────────
calib = out / "calib"
shutil.rmtree(calib, ignore_errors=True)
calib.mkdir()
imgs = sorted((config.DATASET_DIR / "images").rglob("*.jpg"))
random.Random(0).shuffle(imgs)
for i, p in enumerate(imgs[:CALIB_MAX]):
    shutil.copy2(p, calib / f"{i:04d}.jpg")  # 번호로 이름 바꿈 (폴더 이름 · 날짜 정보 안 남김)
print(f"보정용 사진 {min(len(imgs), CALIB_MAX)}장 → {calib}")
if len(imgs) < 64:
    print("  ⚠ 64장보다 적음 → Hailo 변환 정확도가 떨어질 수 있음. 07 로 더 모으기 권장")

# ── ③ 이름 목록 + 변환 명령 파일 ─────────────────────────────────────
shutil.copy2(config.MY_LABELS, out / "my_best.labels.json")
script = f"""#!/usr/bin/env bash
# x86 리눅스 PC (또는 윈도우 WSL2 Ubuntu) 에서 실행. 라즈베리파이에서는 안 됨.
# 준비: Hailo 개발자 사이트에서 Dataflow Compiler + Model Zoo 설치
#       ⚠ 자동차 Pi 의 HailoRT 4.23.0 과 짝이 맞는 버전으로 (같은 시기 'AI Software Suite')
#       ⚠ 먼저 확인: hailomz compile --help 또는 Model Zoo 목록에 '{hailo_arch}' 가 있어야 함
#         (YOLO11 은 Model Zoo 2.14 이후). 변환 뒤 정확도가 많이 떨어지면 → yolov8s 로 다시 학습
set -euo pipefail
cd "$(dirname "$0")"
hailomz compile {hailo_arch} \\
  --ckpt my_best.onnx \\
  --hw-arch hailo8 \\
  --calib-path calib \\
  --classes {len(names)}
mv {hailo_arch}.hef my_best.hef
sha256sum my_best.hef > my_best.hef.sha256        # 지문: 옮긴 뒤 'sha256sum -c' 로 확인
echo "완료: my_best.hef  → mobile_arm/models/ 에 넣기 (my_best.labels.json 도 함께)"
"""
(out / "compile_hef.sh").write_bytes(script.encode("utf-8"))  # 리눅스 줄바꿈(LF) 그대로

print(f"\n준비 완료 → {out}")
print("  my_best.onnx · calib/ · my_best.labels.json · compile_hef.sh")
print("다음: 이 폴더를 x86 리눅스 PC(WSL2)로 복사 → bash compile_hef.sh")
