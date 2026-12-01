"""이름표 달기(라벨링) — 사진마다 물체에 상자를 그려 '무엇이 어디 있는지' 저장. PC 에서만 (사진이 밖으로 안 나감).

    python scripts/22_label_tool.py            아직 이름표 없는 사진만 차례로
    python scripts/22_label_tool.py --redo     이미 단 것도 다시 보기

조작 (사진 창에서):
    마우스 끌기        상자 그리기 (물체를 꼭 맞게 감싸기)
    1 2 3 4 ...        지금 그릴 물체 바꾸기 (화면 위에 표시). 처음엔 사진이 든 폴더의 물체
    Space / Enter      저장하고 다음 사진
    z                  마지막 상자 지우기
    n                  '물체 없음' 으로 저장 (빈 바닥 · 손만 나온 사진) → 다음
    b                  이전 사진으로
    q / Esc            끝 (그때까지 한 것은 저장됨)

저장: dataset/labels/<폴더>/<사진이름>.txt  (YOLO 형식: 번호 가운데x 가운데y 너비 높이, 0~1)
      dataset/classes.txt 가 없으면 사진 폴더 이름으로 만든다 (cup, glasses, phone, remote ...)
다 하면: python scripts/13_train.py --check
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402

import config  # noqa: E402
from vision.imgio import load_image  # noqa: E402

DS = config.DATASET_DIR
IMG_DIR, LBL_DIR = DS / "images", DS / "labels"
COLORS = [(0, 200, 0), (0, 140, 255), (255, 80, 0), (200, 0, 200), (0, 220, 220), (120, 120, 255)]
redo = "--redo" in sys.argv

# ── 물체 이름 (번호 = 줄 순서) ──────────────────────────────────────────
classes_file = DS / "classes.txt"
if classes_file.exists():
    names = [n.strip() for n in classes_file.read_text(encoding="utf-8").splitlines() if n.strip()]
else:
    names = sorted(p.name for p in IMG_DIR.iterdir() if p.is_dir())
    classes_file.write_text("\n".join(names) + "\n", encoding="utf-8")
    print(f"물체 이름 목록을 만들었습니다: {classes_file}")
print("물체 번호:", ", ".join(f"{i + 1}={n}" for i, n in enumerate(names)))

images = sorted(IMG_DIR.rglob("*.jpg"))
label_of = lambda p: LBL_DIR / p.relative_to(IMG_DIR).with_suffix(".txt")  # noqa: E731
todo = images if redo else [p for p in images if not label_of(p).exists()]
print(f"사진 {len(images)}장 중 할 것 {len(todo)}장")
if not todo:
    sys.exit("모두 이름표가 있습니다 (다시 보려면 --redo)")

state = {"boxes": [], "drag": None, "cls": 0}


def on_mouse(event, x, y, flags, _):
    if event == cv2.EVENT_LBUTTONDOWN:
        state["drag"] = (x, y, x, y)
    elif event == cv2.EVENT_MOUSEMOVE and state["drag"]:
        state["drag"] = (*state["drag"][:2], x, y)
    elif event == cv2.EVENT_LBUTTONUP and state["drag"]:
        x1, y1, _, _ = state["drag"]
        state["drag"] = None
        if abs(x - x1) > 5 and abs(y - y1) > 5:  # 너무 작은 상자(실수로 클릭)는 무시
            state["boxes"].append((state["cls"], min(x1, x), min(y1, y), max(x1, x), max(y1, y)))


def load_boxes(path, w, h):
    """이미 있는 이름표 읽기 (다시 볼 때)"""
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            c, cx, cy, bw, bh = line.split()
            cx, cy, bw, bh = float(cx) * w, float(cy) * h, float(bw) * w, float(bh) * h
            out.append(
                (int(c), int(cx - bw / 2), int(cy - bh / 2), int(cx + bw / 2), int(cy + bh / 2))
            )
    return out


def save_boxes(path, boxes, w, h):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for c, x1, y1, x2, y2 in boxes:
        x1, x2 = max(0, x1), min(w, x2)  # 화면 밖으로 나간 부분은 잘라냄
        y1, y2 = max(0, y1), min(h, y2)
        lines.append(
            f"{c} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"
        )
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


WIN = "label (drag=box, 1-9=object, Space=next, n=none, z=undo, b=back, q=quit)"
cv2.namedWindow(WIN)
cv2.setMouseCallback(WIN, on_mouse)
i = 0
while 0 <= i < len(todo):
    p = todo[i]
    img = load_image(p)
    if img is None:
        print("  못 읽음:", p.name)
        i += 1
        continue
    h, w = img.shape[:2]
    state["boxes"] = load_boxes(label_of(p), w, h)
    folder = p.parent.name
    state["cls"] = names.index(folder) if folder in names else state["cls"]  # 폴더 물체를 기본으로
    while True:
        view = img.copy()
        for c, x1, y1, x2, y2 in state["boxes"]:
            cv2.rectangle(view, (x1, y1), (x2, y2), COLORS[c % len(COLORS)], 2)
            cv2.putText(
                view,
                names[c],
                (x1, max(15, y1 - 5)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                COLORS[c % len(COLORS)],
                2,
            )
        if state["drag"]:
            x1, y1, x2, y2 = state["drag"]
            cv2.rectangle(view, (x1, y1), (x2, y2), COLORS[state["cls"] % len(COLORS)], 1)
        cv2.rectangle(view, (0, 0), (w, 28), (0, 0, 0), -1)
        cv2.putText(
            view,
            f"[{i + 1}/{len(todo)}] now: {state['cls'] + 1}={names[state['cls']]}   boxes: {len(state['boxes'])}",
            (6, 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
        )
        cv2.imshow(WIN, view)
        k = cv2.waitKey(20) & 0xFF
        if k in (ord(" "), 13):  # 저장하고 다음
            save_boxes(label_of(p), state["boxes"], w, h)
            i += 1
            break
        if k == ord("n"):  # 물체 없음
            save_boxes(label_of(p), [], w, h)
            i += 1
            break
        if k == ord("z") and state["boxes"]:
            state["boxes"].pop()
        if k == ord("b"):
            i = max(0, i - 1)
            break
        if ord("1") <= k <= ord("9") and k - ord("1") < len(names):
            state["cls"] = k - ord("1")
        if k in (ord("q"), 27) or cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
            i = -1
            break
cv2.destroyAllWindows()
done = sum(1 for p in images if label_of(p).exists())
print(f"이름표 있는 사진: {done}/{len(images)}장")
print("다음: python scripts/13_train.py --check")
