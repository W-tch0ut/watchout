"""사진 모으기 화면 (UI) — 카메라 화면을 보면서 물체를 놓고, 버튼(또는 Space)으로 저장.

    python scripts/23_collect_ui.py        (또는 mobile_arm 폴더의 '사진모으기.bat' 더블클릭)

화면 구성:
  왼쪽   손목 카메라 실시간 화면 + 3×3 칸 (물체를 칸마다 골고루 놓기 위한 안내선)
  오른쪽 물체 고르기(칸마다 찍은 장 수) · 찍기 · 마지막 사진 지우기 · 자동 찍기 · 카메라 바꾸기
키보드: Space = 찍기 / 1~9 = 물체 고르기 / z = 마지막 사진 지우기
저장 위치: dataset/images/<물체>/<물체>_wrist_<날짜시각>.jpg  (07 과 같은 곳 → 그다음 22 로 이름표)
사진은 이 PC 안에만 저장된다 (인터넷으로 보내지 않음).
"""

import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402
from PIL import Image, ImageTk  # noqa: E402  (카메라 사진을 창에 그리기)

import config  # noqa: E402
from vision import classes as obj_classes  # noqa: E402  (물체 목록 공용 부품)
from vision.camera import Camera  # noqa: E402
from vision.imgio import load_image, save_image  # noqa: E402

IMG_DIR = config.DATASET_DIR / "images"
DEFAULT_OBJECTS = [
    ("cup", "컵"),
    ("phone", "휴대폰"),
    ("remote", "리모컨"),
    ("glasses", "안경 케이스"),
]  # (폴더 이름, 보이는 이름)
# 물체가 아닌 '사진 묶음' 폴더 — classes.txt 에는 절대 넣지 않음 (이름표 화면에서 상자 · 물체 없음으로 처리)
#   background: 우리 물체가 하나도 없는 사진 (빈 바닥 · 공 · 파이 · 상자 · 전선 · 팔/차 몸체) → 이름표 '∅ 물체 없음'
#   mixed     : 물체 2~3개를 함께 · 겹치게 (+ 모르는 물건 옆에) → 이름표에서 물체마다 상자
PHOTO_GROUPS = obj_classes.PHOTO_GROUPS


def _load_objects():
    """물체 목록 = dataset/classes.txt (+ 한국어 이름) + 사진 묶음 2개. 이름표 화면(24)에서 추가한 것도 여기 나옴"""
    names = obj_classes.load_names(config.DATASET_DIR)
    if not names:
        return DEFAULT_OBJECTS + PHOTO_GROUPS  # 아직 classes.txt 가 없으면 기본 4개
    ko = obj_classes.load_ko(config.DATASET_DIR)
    order = [k for k, _ in DEFAULT_OBJECTS if k in names] + [
        n for n in names if n not in dict(DEFAULT_OBJECTS)
    ]
    return [
        (n, ko.get(n, n)) for n in order
    ] + PHOTO_GROUPS  # 기본 4개 순서 유지 + 새 물체 + 사진 묶음


VIEW_H = 600  # 화면에 보이는 카메라 높이 (픽셀)


class CollectApp:
    def __init__(self, root):
        self.root = root
        self.cam = None
        self.frame = None  # 가장 최근 카메라 사진 (저장용, 안내선 없음)
        self.last_saved = []  # 지우기용: 저장한 파일 순서
        self.flash_until = 0.0  # 찍은 직후 테두리 반짝임
        self.next_auto = 0.0  # 자동 찍기: 다음에 찍을 시각
        root.title("사진 모으기 — mobile_arm (손목 카메라)")

        # ── 왼쪽: 카메라 화면 ──
        self.view = tk.Label(root, bg="black")
        self.view.grid(row=0, column=0, rowspan=2, padx=8, pady=8)

        # ── 오른쪽: 조작판 ──
        side = tk.Frame(root)
        side.grid(row=0, column=1, sticky="n", padx=8, pady=8)
        big = ("맑은 고딕", 13, "bold")
        norm = ("맑은 고딕", 11)

        tk.Label(side, text="① 찍을 물체 고르기", font=big).pack(anchor="w")
        # 물체 목록은 이 화면이 들고 있다 (전역 변수 X, #219). 물체를 추가하면 build_objects 가 다시 읽음
        self.objects = _load_objects()
        self.obj = tk.StringVar(value=self.objects[0][0])
        self.obj_frame = tk.Frame(side)  # 물체 버튼들 (물체가 늘면 다시 그림)
        self.obj_frame.pack(anchor="w")
        self.obj_buttons = {}
        self.build_objects()
        tk.Button(side, text="➕ 새 물체 추가", font=norm, width=24, command=self.add_object).pack(
            anchor="w", pady=(2, 0)
        )

        tk.Label(side, text="② 물체를 칸마다 옮겨 가며 찍기", font=big).pack(
            anchor="w", pady=(14, 0)
        )
        tk.Button(
            side,
            text="📸  찍기  (Space)",
            font=("맑은 고딕", 16, "bold"),
            bg="#2e7d32",
            fg="white",
            width=18,
            pady=8,
            command=self.shoot,
        ).pack(pady=4)
        tk.Button(
            side, text="↶  마지막 사진 지우기  (z)", font=norm, width=24, command=self.undo
        ).pack(pady=2)

        tk.Label(side, text="③ 자동 찍기 (손이 바쁠 때)", font=big).pack(anchor="w", pady=(14, 0))
        row = tk.Frame(side)
        row.pack(anchor="w")
        self.auto = tk.BooleanVar(value=False)
        tk.Checkbutton(
            row, text="자동으로", variable=self.auto, font=norm, command=self.reset_auto
        ).pack(side="left")
        self.interval = tk.IntVar(value=3)
        tk.Spinbox(row, from_=2, to=10, width=3, textvariable=self.interval, font=norm).pack(
            side="left"
        )
        tk.Label(row, text="초마다", font=norm).pack(side="left")
        self.countdown = tk.Label(side, text="", font=("맑은 고딕", 20, "bold"), fg="#c62828")
        self.countdown.pack(anchor="w")

        tk.Label(side, text="카메라", font=big).pack(anchor="w", pady=(14, 0))
        row = tk.Frame(side)
        row.pack(anchor="w")
        tk.Label(row, text="번호", font=norm).pack(side="left")
        self.cam_no = tk.IntVar(value=int(config.CAMERA) if str(config.CAMERA).isdigit() else 1)
        tk.Spinbox(row, from_=0, to=5, width=3, textvariable=self.cam_no, font=norm).pack(
            side="left"
        )
        self.rotate = tk.BooleanVar(value=config.CAMERA_ROTATE == 90)
        tk.Checkbutton(row, text="90° 돌리기", variable=self.rotate, font=norm).pack(
            side="left", padx=6
        )
        tk.Button(row, text="다시 열기", font=norm, command=self.open_camera).pack(side="left")

        tips = (
            "잘 찍는 법\n"
            "• 9칸 모두에 골고루 (가운데 · 아래쪽도!)\n"
            "• 세운 것 · 눕힌 것 · 뒤집은 것\n"
            "• 바닥 · 체스판 종이 위 · 전선 옆\n"
            "• 손은 찍기 전에 화면 밖으로\n"
            "• 물체마다 50장 정도면 충분\n"
            "• ∅ 물체 없음: 빈 바닥 · 공 · 파이 · 상자 · 전선 40~50장\n"
            "• ★ 여러 개: 2~3개 붙이거나 겹치게 40~50장"
        )
        tk.Label(side, text=tips, font=("맑은 고딕", 10), justify="left", fg="#444").pack(
            anchor="w", pady=(14, 0)
        )

        self.thumb = tk.Label(side)  # 방금 찍은 사진 작게
        self.thumb.pack(anchor="w", pady=6)
        self.status = tk.Label(root, text="", font=norm, anchor="w")
        self.status.grid(row=2, column=0, columnspan=2, sticky="we", padx=8, pady=(0, 6))

        root.bind("<space>", lambda e: self.shoot())
        root.bind("z", lambda e: self.undo())
        self.obj.trace_add("write", lambda *a: self.refresh_counts())
        self.classes_mtime = self._classes_mtime()  # 이름표 화면에서 물체를 추가하면 알아채기 위함
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.open_camera()
        self.tick()

    # ── 물체 버튼 · 물체 추가 ──
    def build_objects(self):
        """물체 버튼을 (다시) 그림 + 숫자키 1~9 연결"""
        self.objects = _load_objects()
        for b, _ in self.obj_buttons.values():
            b.destroy()
        self.obj_buttons = {}
        for i, (key, label) in enumerate(self.objects, 1):
            b = tk.Radiobutton(
                self.obj_frame,
                variable=self.obj,
                value=key,
                font=("맑은 고딕", 11),
                anchor="w",
                width=22,
                indicatoron=False,
                selectcolor="#cde8ff",
                pady=4,
            )
            b.pack(anchor="w", pady=1)
            self.obj_buttons[key] = (b, f"{i}. {label}" if i <= 9 else f"   {label}")
        for i, (key, _) in enumerate(self.objects[:9], 1):
            self.root.bind(str(i), lambda e, k=key: (self.obj.set(k), self.refresh_counts()))
        for i in range(len(self.objects) + 1, 10):
            self.root.unbind(str(i))  # 물체가 줄었으면 남는 숫자키는 아무것도 안 고르게
        self.refresh_counts()

    def add_object(self):
        was_auto = self.auto.get()
        self.auto.set(False)  # 이름 쓰는 동안 자동 찍기 멈춤
        got = obj_classes.ask_and_add(config.DATASET_DIR, self.root)
        self.auto.set(was_auto)
        self.reset_auto()
        if not got:
            return
        en, ko = got
        self.classes_mtime = self._classes_mtime()
        self.build_objects()
        self.obj.set(en)  # 바로 새 물체를 찍을 수 있게
        self.say(f"새 물체 추가: {ko} ({en}) — 지금부터 이 물체로 찍힙니다")

    def _classes_mtime(self):
        try:
            return (config.DATASET_DIR / "classes.txt").stat().st_mtime
        except OSError:
            return 0

    # ── 카메라 ──
    def open_camera(self):
        if self.cam:
            self.cam.stop()
            self.cam = None
        try:
            self.cam = Camera(
                str(self.cam_no.get()), config.CAMERA_SIZE, rotate=90 if self.rotate.get() else 0
            ).start()
            self.say(f"카메라 {self.cam_no.get()}번 열림")
        except Exception as e:  # 카메라가 없거나 다른 프로그램이 쓰는 중
            self.say(f"카메라를 열 수 없습니다: {e}")
            messagebox.showerror(
                "카메라",
                f"카메라 {self.cam_no.get()}번을 열 수 없습니다.\n"
                "USB 연결과 번호를 확인하고 '다시 열기'를 눌러 주세요.",
            )

    def tick(self):
        """1초에 약 15번: 카메라 화면 갱신 + 자동 찍기"""
        if self.cam:
            frame, _ = self.cam.latest()
            if frame is not None:
                self.frame = frame
                self.show(frame)
        if self.auto.get():
            left = self.next_auto - time.time()
            if left <= 0:
                self.shoot()
                self.reset_auto()
            else:
                self.countdown.config(text=f"{left:0.0f}초 뒤 찍음" if left >= 0.5 else "찰칵!")
        else:
            self.countdown.config(text="")
        now = time.time()
        if (
            now - getattr(self, "_last_cls_check", 0) > 2
        ):  # 2초마다: 이름표 화면에서 물체를 추가했나?
            self._last_cls_check = now
            m = self._classes_mtime()
            if m != self.classes_mtime:
                self.classes_mtime = m
                self.build_objects()
                self.say("물체 목록이 바뀌어서 버튼을 새로 그렸어요")
        self.root.after(66, self.tick)

    def show(self, frame):
        h, w = frame.shape[:2]
        s = VIEW_H / h
        view = cv2.resize(frame, (int(w * s), VIEW_H))
        vh, vw = view.shape[:2]
        for k in (1, 2):  # 3×3 안내선
            cv2.line(view, (vw * k // 3, 0), (vw * k // 3, vh), (255, 255, 255), 1)
            cv2.line(view, (0, vh * k // 3), (vw, vh * k // 3), (255, 255, 255), 1)
        if time.time() < self.flash_until:  # 찍은 직후 초록 테두리
            cv2.rectangle(view, (0, 0), (vw - 1, vh - 1), (0, 255, 0), 10)
        img = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(view, cv2.COLOR_BGR2RGB)))
        self.view.config(image=img)
        self.view.image = img  # 지워지지 않게 붙잡아 둠

    # ── 찍기 · 지우기 ──
    def shoot(self):
        if self.frame is None:
            self.say("카메라 사진이 아직 없습니다")
            return
        key = self.obj.get()
        folder = IMG_DIR / key
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{key}_wrist_{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
        if not save_image(path, self.frame) or not path.exists():
            self.say(f"✗ 저장 실패: {path}")
            return
        self.last_saved.append(path)
        self.flash_until = time.time() + 0.25
        self.refresh_counts()
        small = cv2.resize(self.frame, (120, int(120 * self.frame.shape[0] / self.frame.shape[1])))
        t = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
        self.thumb.config(image=t)
        self.thumb.image = t
        self.say(f"저장: {path.name}")

    def undo(self):
        if not self.last_saved:
            self.say("지울 사진이 없습니다 (이번에 찍은 것만 지울 수 있음)")
            return
        p = self.last_saved.pop()
        p.unlink(missing_ok=True)
        self.refresh_counts()
        self.say(f"지움: {p.name}")
        prev = self.last_saved[-1] if self.last_saved else None
        img = load_image(prev) if prev else None
        if img is None:
            self.thumb.config(image="")
            return
        small = cv2.resize(img, (120, int(120 * img.shape[0] / img.shape[1])))
        t = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
        self.thumb.config(image=t)
        self.thumb.image = t

    # ── 기타 ──
    def reset_auto(self):
        self.next_auto = time.time() + max(2, int(self.interval.get() or 3))

    def refresh_counts(self):
        for key, (b, label) in self.obj_buttons.items():
            n = len(list((IMG_DIR / key).glob("*.jpg"))) if (IMG_DIR / key).exists() else 0
            b.config(text=f"{label}   ({n}장)")

    def say(self, text):
        self.status.config(text=text)

    def close(self):
        if self.cam:
            self.cam.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    CollectApp(root)
    root.mainloop()
