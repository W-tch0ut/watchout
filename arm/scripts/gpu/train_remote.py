"""GPU 서버에서 돌아가는 학습 프로그램 (PC 의 28_gpu_train_ui.py 가 서버로 올려서 실행한다).
직접 고칠 일은 거의 없음. 13_train.py 와 같은 규칙(사진 80% 학습 · 20% 시험, 사진 크기 640)으로 학습한다.

    CUDA_VISIBLE_DEVICES=1 python train_remote.py --model yolo11s --epochs 150 --patience 30 --batch 16 --name run_1202_1015

⚠️ 공용 서버 규칙: 우리 팀은 GPU 1번만 → 반드시 CUDA_VISIBLE_DEVICES=1 로 실행 (아니면 시작 안 함).
   그러면 프로그램 눈에는 GPU 1번 한 장만 '0번 자리' 로 보여서 다른 GPU 를 건드릴 수 없다.

서버 폴더 모양 (~/mobile_arm_train):
    dataset/classes.txt, dataset/images/<물체>/*.jpg, dataset/labels/<물체>/*.txt   ← PC 에서 보냄
    models/<출발 모델>.pt                                                         ← PC 에서 보냄
    runs/<이름>/status.json      진행 상황 · 물체별 점수 (PC 화면이 이것을 읽음)
    runs/<이름>/weights/best.pt  결과 (PC 화면의 '결과 가져오기' 가 받아 감)
    runs/<이름>/check/*.jpg      시험 사진에 찾은 상자를 그린 것 ('확인 사진 보기' 가 받아 감)
"""

import argparse
import json
import os
import random
import re
import sys
import time
import traceback
from pathlib import Path

HOME = Path(__file__).resolve().parent  # ~/mobile_arm_train
DS = HOME / "dataset"
IMGSZ = 640  # Hailo 변환도 640 → 바꾸지 않기
GOOD = 0.8  # 물체별 점수가 이보다 낮으면 '사진 더 찍기'

ap = argparse.ArgumentParser()
ap.add_argument(
    "--model", required=True, choices=["yolo11n", "yolo11s", "yolov8s", "my_best"]
)  # 정해진 것만
ap.add_argument("--arch", default="")  # my_best 에서 이어갈 때 원래 모델 종류 (예: yolo11s)
ap.add_argument("--epochs", type=int, required=True)
ap.add_argument(
    "--patience", type=int, default=30
)  # 이만큼 바퀴 동안 안 좋아지면 일찍 멈춤 (0 = 끄기)
ap.add_argument("--batch", type=int, default=16)
ap.add_argument("--name", required=True)
a = ap.parse_args()
if not re.fullmatch(r"[A-Za-z0-9_\-]+", a.name):
    sys.exit("name 형식이 이상함")
if os.environ.get("CUDA_VISIBLE_DEVICES") != "1":  # 팀 규칙 지키기 (실수 방지)
    sys.exit("CUDA_VISIBLE_DEVICES=1 로 실행해야 합니다 (우리 팀은 GPU 1번만)")
arch = a.arch if a.model == "my_best" else a.model

run_dir = HOME / "runs" / a.name
run_dir.mkdir(parents=True, exist_ok=True)
status_file = run_dir / "status.json"


def save_status(**kw):
    """진행 상황을 파일에 적는다 (PC 화면이 몇 초마다 읽어 감)."""
    old = json.loads(status_file.read_text()) if status_file.exists() else {}
    old.update(kw, updated=time.strftime("%H:%M:%S"))
    status_file.write_text(json.dumps(old, ensure_ascii=False))


save_status(
    state="준비 중",
    epoch=0,
    epochs=a.epochs,
    model=a.model,
    arch=arch,
    batch=a.batch,
    patience=a.patience,
)
try:
    # ── ① 물체 이름 · 사진과 이름표 짝 맞추기 (13_train.py 와 같은 규칙) ──
    names = [
        n.strip()
        for n in (DS / "classes.txt").read_text(encoding="utf-8").splitlines()
        if n.strip()
    ]
    pairs = []
    for img in sorted((DS / "images").rglob("*.jpg")):
        lbl = DS / "labels" / img.relative_to(DS / "images").with_suffix(".txt")
        if lbl.exists():
            pairs.append(img)
    if len(pairs) < 20:
        raise RuntimeError(f"사진+이름표가 {len(pairs)}장 뿐 (20장 이상 필요)")

    # ── ② 학습 80% · 시험 20% (항상 같은 방식으로 섞음) ──
    random.Random(0).shuffle(pairs)
    n_val = max(1, len(pairs) // 5)
    val = pairs[:n_val]
    (run_dir / "val.txt").write_text("\n".join(str(p) for p in val))
    (run_dir / "train.txt").write_text("\n".join(str(p) for p in pairs[n_val:]))
    data_yaml = run_dir / "data.yaml"
    data_yaml.write_text(
        f"train: {run_dir / 'train.txt'}\nval: {run_dir / 'val.txt'}\n"
        f"names: {json.dumps(dict(enumerate(names)))}\n"
    )
    save_status(state="학습 중", names=names, n_train=len(pairs) - n_val, n_val=n_val)

    # ── ③ 학습 (device=0 = CUDA_VISIBLE_DEVICES 로 보이는 한 장 = 실제 GPU 1번) ──
    from ultralytics import YOLO

    model = YOLO(str(HOME / "models" / f"{a.model}.pt"))

    def on_epoch_end(trainer):  # 한 바퀴 끝날 때마다 점수 기록
        m = trainer.metrics or {}
        save_status(
            epoch=min(
                trainer.epoch + 1, a.epochs
            ),  # 마지막 '최종 검사' 때 한 번 더 불려도 넘치지 않게
            map50=round(float(m.get("metrics/mAP50(B)", 0)), 3),
            map50_95=round(float(m.get("metrics/mAP50-95(B)", 0)), 3),
        )

    model.add_callback("on_fit_epoch_end", on_epoch_end)
    model.train(
        data=str(data_yaml),
        epochs=a.epochs,
        patience=a.patience or a.epochs + 1,
        imgsz=IMGSZ,
        batch=a.batch,
        device=0,
        project=str(HOME / "runs"),
        name=a.name,
        exist_ok=True,
        verbose=False,
        workers=8,
    )

    # ── ④ 물체별 점수 (가장 좋았던 결과 best.pt 로 시험 사진 채점) ──
    save_status(state="채점 중")
    best = YOLO(str(run_dir / "weights" / "best.pt"))
    res = best.val(
        data=str(data_yaml),
        imgsz=IMGSZ,
        device=0,
        plots=False,
        verbose=False,
        project=str(run_dir),
        name="val_check",
        exist_ok=True,
    )
    per_class = {
        names[int(c)]: round(float(v), 3)
        for c, v in zip(res.ap_class_index, res.box.ap50, strict=False)
    }
    save_status(per_class=per_class, good=GOOD)

    # ── ⑤ 눈으로 확인할 사진: 시험 사진에 찾은 상자를 그려 저장 ──
    best.predict(
        source=[str(p) for p in val],
        imgsz=IMGSZ,
        device=0,
        save=True,
        verbose=False,
        project=str(run_dir),
        name="check",
        exist_ok=True,
    )

    (run_dir / "my_best.labels.json").write_text(
        json.dumps({"names": names, "arch": arch, "imgsz": IMGSZ}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    save_status(state="완료")
except KeyboardInterrupt:  # '멈추기' 버튼 (Ctrl+C)
    save_status(state="멈춤")
except Exception as e:  # 오류는 화면에 보이게 기록
    msg = f"{type(e).__name__}: {e}"
    oom = "out of memory" in msg.lower()  # GPU 메모리 부족 → batch 줄이기 안내
    save_status(state="오류", error=msg[:500], oom=oom)
    traceback.print_exc()
