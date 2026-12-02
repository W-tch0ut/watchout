"""이름표 달기 화면 (쉬운 버전) — 버튼으로 조작하고, 언제든 되돌리고, 아무 사진으로나 이동할 수 있다.

    python scripts/24_label_ui.py         (또는 mobile_arm 폴더의 '이름표달기.bat' 더블클릭)

화면 구성:
  왼쪽   사진 (창 크기에 맞춰 커지고 작아짐) — 마우스로 끌면 상자
  오른쪽 물체 버튼 · 이전/다음 · 되돌리기/다시하기 · 상자 지우기 · 물체 없음 · 사진 목록(눌러서 이동)

마우스:
  빈 곳에서 끌기         새 상자 그리기
  상자 안을 누르고 끌기   상자 옮기기 (누르기만 하면 '고르기')
  고른 상자의 모서리 끌기  크기 바꾸기
  상자에 오른쪽 클릭      그 상자 지우기
키보드:
  1~9 물체 고르기 (상자를 골라 둔 상태면 그 상자의 물체도 바뀜)
  Space / → 다음    ← 이전    Ctrl+Z 되돌리기    Ctrl+Y 다시하기
  Delete 고른 상자 지우기    n 물체 없음    Esc 고르기 취소

저장: 바꿀 때마다 바로 저장 (따로 저장 버튼 없음, 창을 그냥 닫아도 됨)
      dataset/labels/<폴더>/<사진이름>.txt  (YOLO 형식, 22_label_tool.py 와 같음 → 13_train.py 가 그대로 씀)
사진은 이 PC 안에서만 읽고 쓴다 (인터넷으로 보내지 않음).
"""

import argparse
import json
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402
from PIL import Image, ImageTk  # noqa: E402  (사진을 창에 그리기)

import config  # noqa: E402
from vision import classes as obj_classes  # noqa: E402  (물체 목록 공용 부품)
from vision.imgio import load_image  # noqa: E402  (한글 경로에서도 되는 사진 읽기)

KOREAN = {
    "cup": "컵",
    "glasses": "안경 케이스",
    "phone": "휴대폰",
    "remote": "리모컨",  # 버튼에 보일 이름
    **dict(obj_classes.PHOTO_GROUPS),
}  # 사진 묶음 폴더: background(물체 없음) · mixed(여러 개)
COLORS = [
    "#22b14c",
    "#ff8c00",
    "#1e90ff",
    "#d63fd6",
    "#00c8c8",
    "#ff5050",
    "#8080ff",
    "#a0a000",
    "#808080",
]
HANDLE = 9  # 모서리 잡는 범위 (화면 픽셀)
WASD = {87: "w", 65: "a", 83: "s", 68: "d"}  # 윈도우 키 번호 → 글자 (Caps Lock 이 켜져도 같게)
MARK = {"done": "✔", "none": "∅", "todo": "  "}  # 사진 목록 표시: 완료 · 물체 없음 · 아직


class LabelApp:
    def __init__(self, root, dataset: Path):
        self.root = root
        self.img_dir, self.lbl_dir = dataset / "images", dataset / "labels"
        self.classes_file = dataset / "classes.txt"
        self.ko_file = dataset / "class_names_ko.json"  # 물체의 한국어 이름 (화면에만 씀)
        self.names = self._load_names(self.classes_file)
        try:
            KOREAN.update(json.loads(self.ko_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.images = sorted(self.img_dir.rglob("*.jpg"))
        if not self.images:
            raise SystemExit(f"사진이 없습니다: {self.img_dir}")
        self.i = 0  # 지금 보는 사진 번호
        self.boxes = []  # 지금 사진의 상자들 [물체번호, x1, y1, x2, y2] (원래 사진 픽셀)
        self.sel = None  # 고른 상자 번호 (없으면 None)
        self.cls = 0  # 새 상자에 붙일 물체 번호
        self.undo, self.redo = [], []  # 되돌리기 · 다시하기 기록 (사진마다 새로)
        self.drag = None  # 마우스 끄는 중인 동작
        self.scale, self.ox, self.oy = 1.0, 0, 0  # 사진 → 화면 비율 · 위치
        self.review_file = dataset / "review.json"  # ⚠ 고칠 사진 목록 (사진 경로, 예: cup/xxx.jpg)
        self.review = self._load_review()
        self.changed = False  # 지금 사진에서 상자를 바꿨는지 (⚠ 자동 해제용)
        self._last_key, self._last_key_t = None, 0.0  # 같은 키를 꾹 누르는 중인지 (되돌리기 묶기)
        self._build_ui()
        first_todo = next((k for k, p in enumerate(self.images) if self.status(p) == "todo"), 0)
        first_flag = next((k for k in range(len(self.images)) if self.flagged(k)), None)
        self.open(
            first_flag if first_flag is not None else first_todo
        )  # ⚠ 고칠 사진 → 없으면 안 한 사진부터

    # ── 파일 ─────────────────────────────────────────────────────────────
    def _load_names(self, f: Path):
        """물체 이름 목록 (번호 = 줄 순서). 없으면 사진 폴더 이름으로 만든다 (22 와 같은 규칙)"""
        if f.exists():
            return [n.strip() for n in f.read_text(encoding="utf-8").splitlines() if n.strip()]
        names = sorted(p.name for p in self.img_dir.iterdir() if p.is_dir())
        f.write_text("\n".join(names) + "\n", encoding="utf-8")
        return names

    # ── ⚠ 고칠 사진 표시 ──
    def _key(self, p: Path) -> str:
        return p.relative_to(self.img_dir).as_posix()

    def _load_review(self):
        try:
            return set(json.loads(self.review_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return set()

    def _save_review(self):
        self.review_file.write_text(
            json.dumps(sorted(self.review), ensure_ascii=False, indent=1), encoding="utf-8"
        )

    def flagged(self, k) -> bool:
        return self._key(self.images[k]) in self.review

    def toggle_flag(self):
        """지금 사진에 ⚠ 표시 붙이기 / 떼기 (r 키)"""
        self.review ^= {self._key(self.images[self.i])}
        self.changed = False  # 직접 붙인 표시는 바로 떼지 않게
        self._save_review()
        self._refresh_list_row(self.i)
        self.redraw()

    def label_path(self, p: Path) -> Path:
        return self.lbl_dir / p.relative_to(self.img_dir).with_suffix(".txt")

    def status(self, p: Path) -> str:
        """done = 상자 있음, none = '물체 없음' 으로 저장, todo = 아직"""
        f = self.label_path(p)
        if not f.exists():
            return "todo"
        return "done" if f.read_text(encoding="utf-8").strip() else "none"

    def read_boxes(self, p: Path):
        out = []
        f = self.label_path(p)
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                c, cx, cy, bw, bh = line.split()
                cx, cy, bw, bh = (
                    float(cx) * self.w,
                    float(cy) * self.h,
                    float(bw) * self.w,
                    float(bh) * self.h,
                )
                out.append([int(c), cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2])
        return out

    def save(self, none=False):
        """지금 사진의 상자를 바로 파일로. 상자가 하나도 없으면 '아직' 으로 되돌림 (none=True 면 '물체 없음')"""
        f = self.label_path(self.images[self.i])
        if not self.boxes and not none:
            f.unlink(missing_ok=True)
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            lines = []
            for c, x1, y1, x2, y2 in self.boxes:
                lines.append(
                    f"{c} {(x1 + x2) / 2 / self.w:.6f} {(y1 + y2) / 2 / self.h:.6f} "
                    f"{(x2 - x1) / self.w:.6f} {(y2 - y1) / self.h:.6f}"
                )
            f.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        self.changed = True
        self._refresh_list_row(self.i)

    # ── 화면 만들기 ──────────────────────────────────────────────────────
    def _build_ui(self):
        r = self.root
        r.title("로봇팔 이름표 달기")
        r.geometry("1200x800")
        try:
            r.state("zoomed")  # 윈도우: 처음부터 크게
        except tk.TclError:
            pass
        big, mid = ("맑은 고딕", 13, "bold"), ("맑은 고딕", 11)

        self.canvas = tk.Canvas(r, bg="#202020", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="left", fill="both", expand=True)
        side = tk.Frame(r, padx=10, pady=8)
        side.pack(side="right", fill="y")

        self.title_lbl = tk.Label(side, font=big, anchor="w", justify="left")
        self.title_lbl.pack(fill="x")
        self.progress_lbl = tk.Label(side, font=mid, anchor="w", fg="#555")
        self.progress_lbl.pack(fill="x", pady=(0, 8))

        tk.Label(side, text="① 물체 고르기 (숫자키)", font=mid, anchor="w").pack(fill="x")
        self.cls_frame = tk.Frame(side)  # 물체 버튼들 (물체를 추가하면 다시 그림)
        self.cls_frame.pack(fill="x")
        self.cls_btns = []
        self._build_class_buttons()
        tk.Button(side, text="➕ 물체 추가", font=mid, command=self.add_class).pack(
            fill="x", pady=(2, 0)
        )

        tk.Label(side, text="② 사진에서 마우스로 끌어 상자 그리기", font=mid, anchor="w").pack(
            fill="x", pady=(10, 0)
        )
        row = tk.Frame(side)
        row.pack(fill="x", pady=4)
        tk.Button(row, text="↶ 되돌리기", font=mid, command=self.do_undo).pack(
            side="left", expand=True, fill="x"
        )
        tk.Button(row, text="↷ 다시하기", font=mid, command=self.do_redo).pack(
            side="left", expand=True, fill="x"
        )
        row = tk.Frame(side)
        row.pack(fill="x")
        tk.Button(row, text="🗑 고른 상자 지우기", font=mid, command=self.delete_selected).pack(
            side="left", expand=True, fill="x"
        )
        tk.Button(row, text="모두 지우기", font=mid, command=self.clear_all).pack(
            side="left", expand=True, fill="x"
        )

        tk.Label(side, text="③ 다음 사진으로 (자동 저장)", font=mid, anchor="w").pack(
            fill="x", pady=(10, 0)
        )
        row = tk.Frame(side)
        row.pack(fill="x", pady=4)
        tk.Button(row, text="◀ 이전", font=big, command=self.prev).pack(
            side="left", expand=True, fill="x"
        )
        tk.Button(row, text="다음 ▶", font=big, bg="#ddeeff", command=self.next).pack(
            side="left", expand=True, fill="x"
        )
        tk.Button(side, text="∅ 물체 없음 (빈 바닥) → 다음", font=mid, command=self.mark_none).pack(
            fill="x"
        )
        tk.Button(side, text="⏭ 아직 안 한 사진으로", font=mid, command=self.next_todo).pack(
            fill="x", pady=(4, 0)
        )

        tk.Label(side, text="④ 고칠 사진 (상자가 물체 일부만 감싼 것)", font=mid, anchor="w").pack(
            fill="x", pady=(10, 0)
        )
        self.only_review = tk.BooleanVar(value=bool(self.review))  # 고칠 사진이 있으면 처음부터 켬
        tk.Checkbutton(
            side,
            text="⚠ 고칠 사진만 차례로 보기 (다음·이전이 ⚠ 만 감)",
            variable=self.only_review,
            font=mid,
            fg="#c60",
            command=self._on_only_review,
        ).pack(anchor="w")
        tk.Button(side, text="⚠ 이 사진 표시 / 해제 (r)", font=mid, command=self.toggle_flag).pack(
            fill="x"
        )

        tk.Label(
            side, text="사진 목록 (눌러서 이동)  ✔완료 ∅없음 ⚠고칠것", font=mid, anchor="w"
        ).pack(fill="x", pady=(10, 0))
        lf = tk.Frame(side)
        lf.pack(fill="both", expand=True)
        sb = tk.Scrollbar(lf)
        sb.pack(side="right", fill="y")
        self.listbox = tk.Listbox(
            lf,
            font=("Consolas", 11),
            width=26,
            yscrollcommand=sb.set,
            activestyle="none",
            exportselection=False,
        )
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.config(command=self.listbox.yview)
        for k in range(len(self.images)):
            self.listbox.insert("end", self._list_text(k))
        self.listbox.bind("<<ListboxSelect>>", self._on_list)

        tk.Label(
            side,
            text="Shift+끌기 = 상자 안에서도 새 상자 · 오른쪽 클릭 = 지우기\n"
            "모서리 끌기 = 크기 · Ctrl+Z 되돌리기 · Space 다음 · ← 이전 · r = ⚠ 표시\n"
            "⌨ 고른 상자: W A S D 옮기기 · Shift+WASD 그쪽 변 넓히기\n"
            "   Ctrl+WASD 그쪽 변 좁히기 · Tab 다음 상자 고르기 (한/영 키는 '영')",
            font=("맑은 고딕", 9),
            fg="#777",
            justify="left",
        ).pack(fill="x", pady=(6, 0))

        c = self.canvas
        c.bind("<Configure>", lambda e: self.redraw())  # 창 크기 바뀌면 사진도 맞춰서
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<Button-3>", self.on_right)
        c.bind("<Motion>", self.on_move)
        c.bind("<Leave>", lambda e: c.delete("cross"))
        r.bind("<space>", lambda e: self.next())
        r.bind("<Right>", lambda e: self.next())
        r.bind("<Left>", lambda e: self.prev())
        r.bind("r", lambda e: self.toggle_flag())
        r.bind("<Control-z>", lambda e: self.do_undo())
        r.bind("<Control-y>", lambda e: self.do_redo())
        r.bind("<Delete>", lambda e: self.delete_selected())
        r.bind("<BackSpace>", lambda e: self.delete_selected())
        r.bind("<Escape>", lambda e: self.select(None))
        r.bind("n", lambda e: self.mark_none())
        r.bind("<KeyPress>", self.on_key, add="+")  # W A S D 로 상자 다듬기

    # ── 물체 버튼 · 물체 추가 ──
    def _build_class_buttons(self):
        for b in self.cls_btns:
            b.destroy()
        self.cls_btns = []
        big = ("맑은 고딕", 13, "bold")
        for k, n in enumerate(self.names):
            key = f"{k + 1}" if k < 9 else "  "  # 숫자키는 1~9 까지
            b = tk.Button(
                self.cls_frame,
                text=f"{key}  {KOREAN.get(n, n)} ({n})",
                font=big,
                anchor="w",
                fg="white",
                bg=COLORS[k % len(COLORS)],
                activebackground=COLORS[k % len(COLORS)],
                command=lambda k=k: self.pick_class(k),
            )
            b.pack(fill="x", pady=2)
            self.cls_btns.append(b)
        for k in range(min(9, len(self.names))):
            self.root.bind(str(k + 1), lambda e, k=k: self.pick_class(k))

    def add_class(self):
        """새 물체를 목록 맨 끝에 추가 (공용 부품 vision/classes.py — 사진 모으기 화면과 같은 규칙)"""
        got = obj_classes.ask_and_add(self.classes_file.parent, self.root)
        if not got:
            return
        en, ko = got
        self.names = obj_classes.load_names(self.classes_file.parent)
        KOREAN[en] = ko
        self._build_class_buttons()
        self.cls = len(self.names) - 1  # 새 물체를 '그릴 물체' 로 (고른 상자는 안 바꿈)
        self._update_titles()
        messagebox.showinfo(
            "추가함",
            f"{len(self.names)}번 '{ko}' ({en}) 를 추가했어요.\n\n"
            f"이 물체 사진은 '로봇팔 사진 모으기' 화면에서 찍을 수 있어요.\n"
            f"(그 화면이 켜져 있으면 껐다 켜야 새 물체가 보여요)",
            parent=self.root,
        )

    def _list_text(self, k):
        p = self.images[k]
        mark = "⚠" if self.flagged(k) else MARK[self.status(p)]
        return f"{mark} {k + 1:3d} {p.parent.name}"

    def _refresh_list_row(self, k):
        self.listbox.delete(k)
        self.listbox.insert(k, self._list_text(k))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(self.i)
        self.listbox.see(self.i)
        self._update_titles()

    def _update_titles(self):
        st = [self.status(p) for p in self.images]
        p = self.images[self.i]
        self.title_lbl.config(
            text=f"사진 {self.i + 1} / {len(self.images)}   ({KOREAN.get(p.parent.name, p.parent.name)})"
        )
        self.progress_lbl.config(
            text=f"완료 {st.count('done')} · 물체 없음 {st.count('none')} · 남음 {st.count('todo')}"
            f" · ⚠ 고칠 것 {len(self.review)}"
        )
        for k, b in enumerate(self.cls_btns):  # 지금 물체 버튼은 눌린 모양 + 테두리
            b.config(relief="sunken" if k == self.cls else "raised", bd=5 if k == self.cls else 2)

    def _on_list(self, _e):
        sel = self.listbox.curselection()
        if sel and sel[0] != self.i:
            self.open(sel[0])

    # ── 사진 이동 ────────────────────────────────────────────────────────
    def open(self, k):
        if not 0 <= k < len(self.images):
            return
        img = load_image(self.images[k])
        if img is None:
            print("못 읽음:", self.images[k])
            return
        old = getattr(self, "i", None)
        if old is not None and old != k and self.changed and self.flagged(old):
            self.review.discard(
                self._key(self.images[old])
            )  # ⚠ 사진을 고치고 넘어가면 표시 자동 해제
            self._save_review()
            self._refresh_list_row(old)
        self.changed = False
        self.i = k
        self.img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        self.h, self.w = img.shape[:2]
        self.boxes = self.read_boxes(self.images[k])
        self.sel, self.drag = None, None
        self.undo, self.redo = [], []
        folder = self.images[k].parent.name
        if folder in self.names:  # 처음엔 사진 폴더의 물체로
            self.cls = self.names.index(folder)
        self._refresh_list_row(k)
        self.redraw()

    def next(self):
        if self.only_review.get():
            return self._step_review(+1)
        self.open(self.i + 1) if self.i + 1 < len(self.images) else self.next_todo()

    def prev(self):
        if self.only_review.get():
            return self._step_review(-1)
        self.open(self.i - 1)

    def _step_review(self, d):
        """⚠ 사진만 차례로 (지금 사진은 넘어가면서 고쳤으면 표시가 풀림)"""
        n = len(self.images)
        cur = self._key(self.images[self.i])
        left = self.review - ({cur} if self.changed else set())  # 지금 것을 고쳤으면 빼고 셈
        for s in range(1, n + 1):
            k = (self.i + d * s) % n
            if self._key(self.images[k]) in left and k != self.i:
                return self.open(k)
        if self.changed and cur in self.review:  # 마지막 ⚠ 를 고친 경우
            self.review.discard(cur)
            self._save_review()
            self.changed = False
            self._refresh_list_row(self.i)
            self.redraw()
        if not self.review:
            self.only_review.set(False)
            self.title_lbl.config(text="🎉 고칠 사진을 다 고쳤어요!")

    def _on_only_review(self):
        if self.only_review.get() and self.review and not self.flagged(self.i):
            self._step_review(+1)

    def next_todo(self):
        n = len(self.images)
        for d in range(1, n + 1):  # 지금 다음부터 한 바퀴 돌며 찾기
            k = (self.i + d) % n
            if self.status(self.images[k]) == "todo":
                return self.open(k)
        self.title_lbl.config(text="🎉 모든 사진 끝!")

    def mark_none(self):
        self._remember()
        self.boxes = []
        self.save(none=True)
        self.next()

    # ── 되돌리기 ─────────────────────────────────────────────────────────
    def _snapshot(self):
        return [list(b) for b in self.boxes]

    def _remember(self, snap=None):
        """바꾸기 직전 상태를 기록 (되돌리기용)"""
        self.undo.append(snap if snap is not None else self._snapshot())
        self.redo.clear()

    def _keep_sel(self):
        """되돌린 뒤에도 고른 상자가 아직 있으면 그대로 골라 둠"""
        if self.sel is not None and self.sel >= len(self.boxes):
            self.sel = None

    def do_undo(self):
        if self.undo:
            self.redo.append(self._snapshot())
            self.boxes = self.undo.pop()
            self._keep_sel()
            self.save()
            self.redraw()

    def do_redo(self):
        if self.redo:
            self.undo.append(self._snapshot())
            self.boxes = self.redo.pop()
            self._keep_sel()
            self.save()
            self.redraw()

    # ── 키보드로 상자 다듬기 ─────────────────────────────────────────────
    def on_key(self, e):
        """W A S D = 고른 상자 옮기기 / Shift = 그쪽 변 넓히기 / Ctrl = 그쪽 변 좁히기 / Tab = 다음 상자"""
        if e.keysym == "Tab":
            if self.boxes:
                self.select(0 if self.sel is None else (self.sel + 1) % len(self.boxes))
            return "break"  # Tab 이 다른 버튼으로 넘어가지 않게
        k = WASD.get(e.keycode) or (
            e.keysym.lower() if e.keysym.lower() in ("w", "a", "s", "d") else None
        )
        if not k or not self.boxes:
            return
        if self.sel is None:  # 고른 상자가 없으면 마지막 상자
            self.sel = len(self.boxes) - 1
        shift, ctrl = bool(e.state & 0x0001), bool(e.state & 0x0004)
        now = time.time()
        mode = (k, shift, ctrl)
        if not (
            self._last_key == mode and now - self._last_key_t < 1.0
        ):  # 꾹 누르는 동안은 되돌리기 한 번으로
            self._remember()
        self._last_key, self._last_key_t = mode, now
        step = max(1.0, 2 / self.scale)  # 화면에서 2픽셀만큼
        c, x1, y1, x2, y2 = self.boxes[self.sel]
        dx, dy = {"w": (0, -1), "s": (0, 1), "a": (-1, 0), "d": (1, 0)}[k]
        if not shift and not ctrl:  # 옮기기 (사진 밖으로는 못 나감)
            mx = min(max(dx * step, -x1), self.w - x2)
            my = min(max(dy * step, -y1), self.h - y2)
            x1, x2, y1, y2 = x1 + mx, x2 + mx, y1 + my, y2 + my
        else:
            sgn = step if shift else -step  # Shift = 바깥으로(넓힘), Ctrl = 안으로(좁힘)
            if k == "w":
                y1 = min(max(y1 - sgn, 0), y2 - 3)
            elif k == "s":
                y2 = max(min(y2 + sgn, self.h), y1 + 3)
            elif k == "a":
                x1 = min(max(x1 - sgn, 0), x2 - 3)
            else:
                x2 = max(min(x2 + sgn, self.w), x1 + 3)
        self.boxes[self.sel] = [c, x1, y1, x2, y2]
        self.save()
        self.redraw()
        return "break"

    # ── 상자 고치기 ──────────────────────────────────────────────────────
    def pick_class(self, k):
        self.cls = k
        if (
            self.sel is not None and self.boxes[self.sel][0] != k
        ):  # 고른 상자가 있으면 그 물체도 바꿈
            self._remember()
            self.boxes[self.sel][0] = k
            self.save()
        self._update_titles()
        self.redraw()

    def select(self, k):
        self.sel = k
        if k is not None:
            self.cls = self.boxes[k][0]
        self._update_titles()
        self.redraw()

    def delete_selected(self):
        if self.sel is not None:
            self._remember()
            del self.boxes[self.sel]
            self.sel = None
            self.save()
            self.redraw()

    def clear_all(self):
        if self.boxes:
            self._remember()
            self.boxes, self.sel = [], None
            self.save()
            self.redraw()

    # ── 좌표 바꾸기 (화면 ↔ 사진) ────────────────────────────────────────
    def to_img(self, x, y):
        ix = min(max((x - self.ox) / self.scale, 0), self.w)  # 사진 밖으로 나가면 가장자리로
        iy = min(max((y - self.oy) / self.scale, 0), self.h)
        return ix, iy

    def to_screen(self, ix, iy):
        return ix * self.scale + self.ox, iy * self.scale + self.oy

    def box_at(self, x, y):
        """화면 (x, y) 를 덮는 상자 번호 (겹치면 작은 상자 먼저)"""
        ix, iy = self.to_img(x, y)
        hits = [
            k
            for k, (_, x1, y1, x2, y2) in enumerate(self.boxes)
            if x1 <= ix <= x2 and y1 <= iy <= y2
        ]
        return min(
            hits,
            key=lambda k: (
                (self.boxes[k][3] - self.boxes[k][1]) * (self.boxes[k][4] - self.boxes[k][2])
            ),
            default=None,
        )

    def corner_at(self, x, y):
        """고른 상자의 모서리 근처면 (상자번호, 반대쪽 모서리 사진좌표)"""
        if self.sel is None:
            return None
        _, x1, y1, x2, y2 = self.boxes[self.sel]
        for cx, cy, fx, fy in (
            (x1, y1, x2, y2),
            (x2, y1, x1, y2),
            (x1, y2, x2, y1),
            (x2, y2, x1, y1),
        ):
            sx, sy = self.to_screen(cx, cy)
            if abs(sx - x) <= HANDLE and abs(sy - y) <= HANDLE:
                return fx, fy
        return None

    # ── 마우스 ───────────────────────────────────────────────────────────
    def on_press(self, e):
        snap = self._snapshot()
        if e.state & 0x0001:  # Shift 누른 채 → 어디서든 새 상자 (다른 상자 안에서도)
            self.select(None)
            self.drag = {"mode": "draw", "start": (e.x, e.y), "now": (e.x, e.y)}
            return
        corner = self.corner_at(e.x, e.y)
        if corner:  # 모서리 → 크기 바꾸기
            self.drag = {"mode": "resize", "fixed": corner, "snap": snap}
            return
        k = self.box_at(e.x, e.y)
        if k is not None:  # 상자 안 → 고르고 옮기기 준비
            self.select(k)
            ix, iy = self.to_img(e.x, e.y)
            self.drag = {
                "mode": "move",
                "start": (ix, iy),
                "orig": list(self.boxes[k]),
                "snap": snap,
            }
            return
        self.select(None)  # 빈 곳 → 새 상자
        self.drag = {"mode": "draw", "start": (e.x, e.y), "now": (e.x, e.y)}

    def on_drag(self, e):
        d = self.drag
        if not d:
            return
        if d["mode"] == "draw":
            d["now"] = (e.x, e.y)
        elif d["mode"] == "move":
            ix, iy = self.to_img(e.x, e.y)
            c, x1, y1, x2, y2 = d["orig"]
            dx = min(max(ix - d["start"][0], -x1), self.w - x2)  # 사진 밖으로 못 나가게
            dy = min(max(iy - d["start"][1], -y1), self.h - y2)
            self.boxes[self.sel] = [c, x1 + dx, y1 + dy, x2 + dx, y2 + dy]
        elif d["mode"] == "resize":
            ix, iy = self.to_img(e.x, e.y)
            fx, fy = d["fixed"]
            self.boxes[self.sel][1:] = [min(fx, ix), min(fy, iy), max(fx, ix), max(fy, iy)]
        self.redraw()
        self.on_move(e)

    def on_release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if d["mode"] == "draw":
            (sx, sy), (ex, ey) = d["start"], (e.x, e.y)
            if abs(ex - sx) > 6 and abs(ey - sy) > 6:  # 너무 작은 상자(실수 클릭)는 무시
                x1, y1 = self.to_img(min(sx, ex), min(sy, ey))
                x2, y2 = self.to_img(max(sx, ex), max(sy, ey))
                self._remember()
                self.boxes.append([self.cls, x1, y1, x2, y2])
                self.sel = len(self.boxes) - 1
                self.save()
        elif self._snapshot() != d["snap"]:  # 옮기기 · 크기 바꾸기를 실제로 했으면
            b = self.boxes[self.sel]
            if b[3] - b[1] < 3 or b[4] - b[2] < 3:  # 너무 납작해졌으면 취소
                self.boxes = d["snap"]
            else:
                self._remember(d["snap"])
                self.save()
        self.redraw()

    def on_right(self, e):
        k = self.box_at(e.x, e.y)
        if k is not None:
            self.sel = k
            self.delete_selected()

    def on_move(self, e):
        """마우스 따라 가는 십자선 (상자 맞추기 쉽게) + 모서리 위에선 커서 모양 바꾸기"""
        c = self.canvas
        c.delete("cross")
        c.create_line(e.x, 0, e.x, c.winfo_height(), fill="#ffff66", dash=(3, 3), tags="cross")
        c.create_line(0, e.y, c.winfo_width(), e.y, fill="#ffff66", dash=(3, 3), tags="cross")
        if self.drag is None:
            c.config(
                cursor="crosshair"
                if e.state & 0x0001
                # Shift = 새 상자 모양
                else "sizing"
                if self.corner_at(e.x, e.y)
                else "fleur"
                if self.box_at(e.x, e.y) is not None
                else "crosshair"
            )

    # ── 그리기 ───────────────────────────────────────────────────────────
    def redraw(self):
        c = self.canvas
        cw, ch = max(c.winfo_width(), 50), max(c.winfo_height(), 50)
        self.scale = min(cw / self.w, ch / self.h)  # 창에 꽉 차게 (비율 유지)
        dw, dh = int(self.w * self.scale), int(self.h * self.scale)
        self.ox, self.oy = (cw - dw) // 2, (ch - dh) // 2
        self.photo = ImageTk.PhotoImage(self.img.resize((dw, dh)))
        c.delete("all")
        c.create_image(self.ox, self.oy, image=self.photo, anchor="nw")
        for k, (cls, x1, y1, x2, y2) in enumerate(self.boxes):
            col = COLORS[cls % len(COLORS)]
            sx1, sy1 = self.to_screen(x1, y1)
            sx2, sy2 = self.to_screen(x2, y2)
            c.create_rectangle(sx1, sy1, sx2, sy2, outline=col, width=4 if k == self.sel else 2)
            name = KOREAN.get(self.names[cls], self.names[cls])
            c.create_rectangle(sx1, sy1 - 22, sx1 + 12 * len(name) + 30, sy1, fill=col, outline=col)
            c.create_text(
                sx1 + 4,
                sy1 - 11,
                text=f"{cls + 1} {name}",
                fill="white",
                anchor="w",
                font=("맑은 고딕", 11, "bold"),
            )
            if k == self.sel:  # 고른 상자: 모서리 손잡이
                for hx, hy in ((sx1, sy1), (sx2, sy1), (sx1, sy2), (sx2, sy2)):
                    c.create_rectangle(
                        hx - 5, hy - 5, hx + 5, hy + 5, fill="white", outline=col, width=2
                    )
        d = self.drag
        if d and d["mode"] == "draw":  # 그리는 중인 상자 (점선)
            col = COLORS[self.cls % len(COLORS)]
            c.create_rectangle(*d["start"], *d["now"], outline=col, width=2, dash=(6, 3))
        if not self.boxes:
            c.create_text(
                cw // 2,
                20,
                text="마우스로 물체를 끌어서 상자를 그려 주세요",
                fill="white",
                font=("맑은 고딕", 14, "bold"),
            )
        elif self.flagged(self.i):  # ⚠ 사진: 무엇을 고칠지 위에 안내 (주황 띠)
            c.create_rectangle(0, 0, cw, 34, fill="#c65a00", outline="")
            c.create_text(
                cw // 2,
                17,
                text="⚠ 상자가 물체 일부만 감쌈 → 상자를 눌러 모서리를 끌어 물체 끝까지 넓혀 주세요"
                " (맞으면 r 로 해제)",
                fill="white",
                font=("맑은 고딕", 12, "bold"),
            )


def main():
    ap = argparse.ArgumentParser(description="이름표 달기 화면")
    ap.add_argument(
        "--dataset", type=Path, default=config.DATASET_DIR, help="사진 폴더 (기본 dataset)"
    )
    args = ap.parse_args()
    root = tk.Tk()
    LabelApp(root, args.dataset)
    root.mainloop()


if __name__ == "__main__":
    main()
