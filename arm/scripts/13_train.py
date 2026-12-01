"""내 물체 학습 (YOLO11s 에서 출발, config.MY_BASE_NAME). 사진 모으기(07) → 이름표 달기 → 이것 실행.
사람 감지는 따로 기본 모델(YOLOv8s)이 맡으므로, 여기서는 내 물체만 가르치면 된다.

    python scripts/13_train.py --check            준비 상태만 확인 (학습 안 함, 금방 끝남)
    python scripts/13_train.py                    학습 (기본 100바퀴)
    python scripts/13_train.py --epochs 30        바퀴 수 바꾸기 (적으면 빠르지만 덜 똑똑함)

폴더 모양 (이름표 프로그램에서 'YOLO 형식' 으로 내보낸 뒤 이렇게 놓기):
    dataset/classes.txt                    물체 이름, 한 줄에 하나 (순서 = 번호 0, 1, 2 ...)
    dataset/images/<물체>/사진.jpg          07_collect_images.py 가 모은 사진
    dataset/labels/<물체>/사진.txt          같은 이름의 이름표 (한 줄 = 번호 x y 너비 높이, 0~1)

결과: models/my_best.pt + models/my_best.labels.json
      → 다음부터 06 · 11 이 기본 모델(사람 감지)과 '함께' 자동으로 씀
그래픽카드(GPU)가 없는 PC 는 아주 느림 → 시험은 --epochs 3, 진짜 학습은 Google Colab 권장
Hailo 로 옮길 때 사진 크기는 640 고정 (Hailo 변환 설정과 맞춤)
"""

import json
import random
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

args = sys.argv[1:]
check_only = "--check" in args
epochs = int(args[args.index("--epochs") + 1]) if "--epochs" in args else 100
IMGSZ = 640  # Hailo 변환도 640 → 바꾸지 않기

ds = config.DATASET_DIR
classes_file = ds / "classes.txt"

# ── ① 물체 이름 확인 ─────────────────────────────────────────────────
if not classes_file.exists():
    sys.exit(
        f"없음: {classes_file}\n  → 물체 이름을 한 줄에 하나씩 적은 파일을 만드세요 (예: my_cup)"
    )
names = [n.strip() for n in classes_file.read_text(encoding="utf-8").splitlines() if n.strip()]
bad = [n for n in names if not n.replace("_", "").isalnum()]
if not names or bad:
    sys.exit(f"이름은 영어 · 숫자 · _ 만 가능합니다: {bad or '(비어 있음)'}")
if "person" in names:
    print("  참고: 'person' 은 기본 모델이 이미 찾으므로 내 모델에서는 빼도 됩니다")

# ── ② 사진과 이름표 짝 맞추기 ────────────────────────────────────────
pairs, no_label, broken = [], [], []
for img in sorted((ds / "images").rglob("*.jpg")):
    lbl = (
        ds / "labels" / img.relative_to(ds / "images").with_suffix(".txt")
    )  # images ↔ labels 같은 자리
    if not lbl.exists():
        no_label.append(img)
        continue
    for line in lbl.read_text(encoding="utf-8").splitlines():  # 이름표 내용이 올바른지
        parts = line.split()
        if not parts:
            continue
        ok = len(parts) == 5 and parts[0].isdigit() and int(parts[0]) < len(names)
        ok = ok and all(0.0 <= float(v) <= 1.0 for v in parts[1:])
        if not ok:
            broken.append(f"{lbl.name}: '{line}'")
            break
    else:
        pairs.append(img)

print(f"물체 이름 {len(names)}개: {names}")
print(
    f"사진+이름표 {len(pairs)}장  |  이름표 없는 사진 {len(no_label)}장  |  잘못된 이름표 {len(broken)}개"
)
for b in broken[:5]:
    print("   잘못됨:", b)
if broken:
    sys.exit("잘못된 이름표를 먼저 고치세요 (번호가 classes.txt 보다 크거나, 숫자가 0~1 밖)")
if len(pairs) < 20:
    sys.exit("사진+이름표가 20장보다 적습니다 → 07 로 더 모으고 이름표를 다세요 (권장 200장 이상)")

# ── ③ 학습용 80% · 시험용 20% 나누기 (항상 같은 방식으로 섞음) ──────────
random.Random(0).shuffle(pairs)
n_val = max(1, len(pairs) // 5)
(ds / "val.txt").write_text("\n".join(str(p) for p in pairs[:n_val]), encoding="utf-8")
(ds / "train.txt").write_text("\n".join(str(p) for p in pairs[n_val:]), encoding="utf-8")
data_yaml = ds / "data.yaml"
data_yaml.write_text(
    f"train: {(ds / 'train.txt').as_posix()}\nval: {(ds / 'val.txt').as_posix()}\n"
    f"names: {json.dumps(dict(enumerate(names)), ensure_ascii=False)}\n",
    encoding="utf-8",
)
print(f"학습 {len(pairs) - n_val}장 / 시험 {n_val}장 → {data_yaml}")
if check_only:
    sys.exit("준비 완료 (--check 이라 학습은 안 함)")

# ── ④ 학습 ──────────────────────────────────────────────────────────
from ultralytics import YOLO  # noqa: E402

if not config.MY_BASE_PT.exists():
    sys.exit(
        f"출발 모델 없음: {config.MY_BASE_PT}  → models/ 에 공식 {config.MY_BASE_NAME}.pt 넣기"
    )
print(
    f"학습 시작: {config.MY_BASE_PT.name} 에서 출발, {epochs}바퀴, 사진 {IMGSZ}  (Ctrl+C 로 중단)"
)
model = YOLO(str(config.MY_BASE_PT))  # 이미 많이 배운 모델에서 출발 → 적은 사진으로도 됨
result = model.train(
    data=str(data_yaml),
    epochs=epochs,
    imgsz=IMGSZ,
    project=str(config.ROOT / "runs"),
    name="my_model",
    exist_ok=True,
    verbose=False,
)

best = Path(result.save_dir) / "weights" / "best.pt"
shutil.copy2(best, config.MY_MODEL_PT)
config.MY_LABELS.write_text(
    json.dumps(
        {"names": names, "arch": config.MY_BASE_NAME, "imgsz": IMGSZ}, ensure_ascii=False, indent=1
    ),
    encoding="utf-8",
)
print(f"\n완료 → {config.MY_MODEL_PT}  (이름표: {config.MY_LABELS.name})")
print(
    "확인: python scripts/06_camera_detect.py   |   Hailo 준비: python scripts/14_export_for_hailo.py"
)
