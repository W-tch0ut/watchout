"""GPU 서버 학습 화면 — 버튼으로 출발 모델 · 바퀴 수 · 일찍 멈추기 · batch 를 직접 고르고, 서버에서 학습시키고, 결과를 받아 온다.

    python scripts/28_gpu_train_ui.py      (또는 mobile_arm 폴더의 'GPU학습.bat' 더블클릭)

순서: ① 서버 상태 새로고침 → ② 고르기 → ③ 사진 보내고 학습 시작 → (진행 상황이 저절로 보임)
      → 끝나면 물체별 점수 표시 → ④ 결과 가져오기 → ⑤ 확인 사진 보기 (시험 사진에 상자 그린 것)
- 공용 서버 팀 규칙: GPU 1번만 (CUDA_VISIBLE_DEVICES=1 로 실행 → 다른 GPU 를 못 건드림).
  메모리가 모자라면 GPU 를 바꾸지 말고 batch 를 줄인다 (화면이 안내함).
- 학습은 서버의 tmux(창을 닫아도 계속 도는 작업 공간) 안에서 돈다 → 이 화면이나 PC 를 꺼도 학습은 계속됨.
  다시 열면 마지막 학습의 진행 상황을 이어서 보여 준다.
- 서버 접속은 SSH 열쇠(~/.ssh/id_ed25519)로 한다. 비밀번호는 이 프로그램에 저장하지 않는다.
- 서버로 가는 것: 학습 사진 · 이름표 · classes.txt · 출발 모델 · 서버용 학습 파일 뿐 (다른 파일은 안 보냄).
- team2 는 팀이 같이 쓰는 계정 → 서버에 비밀 키 · 토큰을 올리지 말 것.
"""

import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

HOST = config.GPU_HOST  # 예: 계정@서버주소 (환경변수 MOBILE_ARM_GPU_HOST)
REMOTE = "mobile_arm_train"  # 서버 홈 아래 작업 폴더
PY = "~/yolo_env/bin/python"  # 서버에 만들어 둔 학습 도구 상자(가상환경)
TMUX = "yolo_train"  # 서버 tmux 작업 공간 이름
GPU = "1"  # 공용 서버 팀 규칙: 우리 팀은 GPU 1번만 (바꾸지 않기)
MODELS = {
    "yolo11s": "yolo11s (보통 · 추천)",
    "yolo11n": "yolo11n (작음 · 가장 빠름)",
    "yolov8s": "yolov8s (Hailo 변환이 잘 안 될 때)",
    "my_best": "지난번 내 결과에서 이어서 (사진을 조금 더 찍었을 때)",
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 윈도우에서 검은 창 안 뜨게


def ssh(cmd, data=None, timeout=60, tries=2):
    """서버에서 명령 하나 실행 → (성공 여부, 출력, 오류글). 비밀번호를 묻지 않게 BatchMode.
    - 보낼 데이터가 없으면 입력을 '빈 것'(DEVNULL)으로 → 검은 창의 키보드 입력을 붙잡고 멈추는 일 방지
    - ServerAlive: 5초마다 서버가 살아 있는지 물어서, 연결이 조용히 끊기면 15초 안에 알아챔
    - 접속 문제(코드 255)나 시간 초과면 한 번 더 시도"""
    opts = [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "ServerAliveInterval=5",
        "-o",
        "ServerAliveCountMax=3",
    ]
    err = ""
    for _ in range(tries):
        try:
            p = subprocess.run(
                ["ssh", *opts, HOST, cmd],
                input=data,
                stdin=subprocess.DEVNULL if data is None else None,
                capture_output=True,
                timeout=timeout,
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            err = f"서버 응답 없음 ({timeout}초) — 인터넷이 잠깐 끊겼을 수 있어요"
            continue
        if p.returncode != 255:  # 255 = 접속 자체가 끊김 → 다시 시도
            return p.returncode == 0, p.stdout, p.stderr.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
    return False, b"", err


def make_upload(model):
    """보낼 파일들을 하나의 묶음(tar)으로 만든다 — 메모리 안에서만, 한글 경로도 문제없음."""
    buf = io.BytesIO()
    ds = config.DATASET_DIR
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(ds / "classes.txt", "dataset/classes.txt")
        for sub in ("images", "labels"):  # 사진과 이름표만 (old_ 보관 폴더 등은 안 보냄)
            for f in sorted((ds / sub).rglob("*")):
                if f.is_file() and f.suffix.lower() in (".jpg", ".txt"):
                    tar.add(f, f"dataset/{f.relative_to(ds).as_posix()}")
        tar.add(config.MODELS_DIR / f"{model}.pt", f"models/{model}.pt")
        tar.add(Path(__file__).parent / "gpu" / "train_remote.py", "train_remote.py")
    return buf.getvalue()


def send_chunked(data, say=print, size=4_000_000):
    """큰 묶음을 4MB 조각으로 나눠 보낸다 (이 네트워크는 한 번에 십몇 MB 보내면 끊김).
    조각마다 3번까지 다시 시도하고, 다 받은 뒤 지문(sha256)이 같은지 확인한 다음 푼다."""
    import hashlib

    ok, _, err = ssh(f"mkdir -p ~/{REMOTE} && chmod 700 ~/{REMOTE} && rm -f ~/{REMOTE}/up.part.*")
    if not ok:
        return f"서버 폴더 준비 실패: {err}"
    parts = [data[i : i + size] for i in range(0, len(data), size)]
    for i, part in enumerate(parts):
        for _ in range(3):
            try:
                if ssh(f"cat > ~/{REMOTE}/up.part.{i:04d}", data=part, timeout=120)[0]:
                    break
            except subprocess.TimeoutExpired:
                pass
        else:
            return f"보내기 실패: {i + 1}번째 조각을 3번 시도했지만 끊김 (인터넷 확인)"
        say(f"보내는 중 … {i + 1}/{len(parts)}")
    want = hashlib.sha256(data).hexdigest()
    ok, out, err = ssh(
        f"cd ~/{REMOTE} && cat up.part.* > up.tar && rm -f up.part.* && sha256sum up.tar"
    )
    if not ok or out.decode().split()[0] != want:
        return "받은 파일이 보낸 것과 다름 — 다시 시도하세요"
    ok, _, err = ssh(f"cd ~/{REMOTE} && rm -rf dataset && tar xf up.tar && rm -f up.tar")
    return None if ok else f"풀기 실패: {err}"


class App:
    def __init__(self, root):
        self.root = root
        root.title("GPU 서버 학습")
        root.geometry("760x620")
        self.run_name = None  # 지금 보고 있는 학습 이름
        self.busy = False
        self.announced = set()  # 끝 안내를 이미 한 학습 이름

        f = ttk.Frame(root, padding=10)
        f.pack(fill="both", expand=True)

        # ① 서버 상태
        top = ttk.LabelFrame(f, text=f"① 서버 상태  ({HOST})", padding=8)
        top.pack(fill="x")
        self.gpu_text = tk.StringVar(value="'새로고침' 을 누르세요")
        ttk.Label(top, textvariable=self.gpu_text, justify="left", font=("Consolas", 10)).pack(
            side="left"
        )
        ttk.Button(top, text="새로고침", command=self.refresh).pack(side="right")

        # ② 고르기
        mid = ttk.LabelFrame(f, text="② 고르기", padding=8)
        mid.pack(fill="x", pady=8)
        ttk.Label(mid, text="GPU").grid(row=0, column=0, sticky="w")
        ttk.Label(mid, text=f"{GPU}번 고정 (공용 서버 · 우리 팀 규칙)", foreground="#0a5").grid(
            row=0, column=1, columnspan=3, sticky="w"
        )

        self.model = tk.StringVar(value="yolo11s")
        ttk.Label(mid, text="출발 모델").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(
            mid, textvariable=self.model, state="readonly", width=14, values=list(MODELS)
        ).grid(row=1, column=1, sticky="w")
        self.model_hint = ttk.Label(mid, foreground="gray")
        self.model_hint.grid(row=1, column=2, columnspan=2, sticky="w")
        self.model.trace_add(
            "write", lambda *_: self.model_hint.config(text=MODELS[self.model.get()])
        )
        self.model_hint.config(text=MODELS["yolo11s"])

        self.epochs = tk.IntVar(value=150)  # 기본 150바퀴 (2026-12-02 결정)
        ttk.Label(mid, text="바퀴 수 (epochs)").grid(row=2, column=0, sticky="w")
        ttk.Spinbox(mid, from_=1, to=1000, increment=10, textvariable=self.epochs, width=8).grid(
            row=2, column=1, sticky="w"
        )
        ttk.Label(mid, text="시험 3 · 기본 150 · 많이 300", foreground="gray").grid(
            row=2, column=2, columnspan=2, sticky="w"
        )

        self.batch = tk.StringVar(value="16")
        ttk.Label(mid, text="한 번에 볼 사진 수 (batch)").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(
            mid, textvariable=self.batch, state="readonly", width=6, values=["8", "16", "32", "64"]
        ).grid(row=3, column=1, sticky="w")
        ttk.Label(mid, text="크면 빠르지만 GPU 메모리를 많이 씀", foreground="gray").grid(
            row=3, column=2, columnspan=2, sticky="w"
        )
        self.patience = tk.IntVar(value=30)
        ttk.Label(mid, text="일찍 멈추기 (patience)").grid(row=4, column=0, sticky="w")
        ttk.Spinbox(mid, from_=0, to=300, increment=10, textvariable=self.patience, width=8).grid(
            row=4, column=1, sticky="w"
        )
        ttk.Label(
            mid, text="이만큼 바퀴 동안 점수가 안 오르면 멈춤 (0 = 끄기)", foreground="gray"
        ).grid(row=4, column=2, columnspan=2, sticky="w")
        ttk.Label(mid, text="사진 크기 640 고정 (Hailo 변환과 맞춤)", foreground="gray").grid(
            row=5, column=0, columnspan=4, sticky="w"
        )

        # ③ 버튼
        btn = ttk.Frame(f)
        btn.pack(fill="x")
        self.b_start = ttk.Button(btn, text="③ 사진 보내고 학습 시작", command=self.start)
        self.b_stop = ttk.Button(btn, text="멈추기", command=self.stop)
        self.b_fetch = ttk.Button(btn, text="④ 결과 가져오기", command=self.fetch)
        self.b_check = ttk.Button(btn, text="⑤ 확인 사진 보기", command=self.fetch_check)
        for b in (self.b_start, self.b_stop, self.b_fetch, self.b_check):
            b.pack(side="left", padx=(0, 6))

        # 진행 상황
        bot = ttk.LabelFrame(f, text="진행 상황", padding=8)
        bot.pack(fill="both", expand=True, pady=8)
        self.prog = ttk.Progressbar(bot, maximum=100)
        self.prog.pack(fill="x")
        self.status = tk.StringVar(value="")
        ttk.Label(bot, textvariable=self.status, font=("맑은 고딕", 11, "bold")).pack(
            anchor="w", pady=4
        )
        self.log = tk.Text(bot, height=14, font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True)

        self.refresh()
        self.root.after(5000, self.poll)

    # ── 공통: 오래 걸리는 일은 뒤에서 돌리고, 끝나면 화면에 반영 ──
    def bg(self, work, done):
        def run():
            try:
                res = work()
            except Exception as e:  # 접속 끊김 등
                res = e
            self.root.after(0, lambda: done(res))

        threading.Thread(target=run, daemon=True).start()

    def say(self, text):
        self.log.config(state="normal")
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    # ① 서버 GPU 상태 + 진행 중인 학습 찾기
    def refresh(self):
        q = (
            "nvidia-smi --query-gpu=index,memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits;"
            f"echo ---; tmux has-session -t {TMUX} 2>/dev/null && echo RUNNING; cat ~/{REMOTE}/current_run 2>/dev/null"
        )

        def done(r):
            if isinstance(r, Exception) or not r[0]:
                self.gpu_text.set(
                    "서버 접속 실패 — 인터넷 · 열쇠 등록을 확인하세요\n"
                    + (str(r) if isinstance(r, Exception) else r[2])[:200]
                )
                return
            gpu_part, rest = r[1].decode().split("---")
            lines = []
            self.gpu_used = {}
            for row in gpu_part.strip().splitlines():
                i, used, total, util = [x.strip() for x in row.split(",")]
                self.gpu_used[i] = int(used)
                who = "비어 있음" if int(used) < 1000 else "누가 쓰는 중"
                mine = "★우리" if i == GPU else "     "
                lines.append(
                    f"{mine} GPU {i}: 메모리 {int(used) / 1024:5.1f}/{int(total) / 1024:.0f} GB  사용률 {util:>3}%  → {who}"
                )
            words = rest.split()
            self.running = "RUNNING" in words
            names = [w for w in words if w != "RUNNING"]
            if names:
                self.run_name = names[-1]
            lines.append(
                "내 학습: "
                + ("돌아가는 중 (" + (self.run_name or "?") + ")" if self.running else "없음")
            )
            self.gpu_text.set("\n".join(lines))
            self.update_buttons()

        self.bg(lambda: ssh(q, timeout=20), done)

    def update_buttons(self):
        running = getattr(self, "running", False)
        self.b_start.config(state="disabled" if running or self.busy else "normal")
        self.b_stop.config(state="normal" if running else "disabled")
        self.b_fetch.config(state="normal" if self.run_name and not self.busy else "disabled")
        self.b_check.config(state="normal" if self.run_name and not self.busy else "disabled")

    # ③ 시작
    def start(self):
        model, batch = self.model.get(), int(self.batch.get())
        try:
            epochs, patience = int(self.epochs.get()), int(self.patience.get())
            assert 1 <= epochs <= 1000 and 0 <= patience <= 1000
        except Exception:
            return messagebox.showwarning(
                "숫자 확인", "바퀴 수는 1 ~ 1000, 일찍 멈추기는 0 ~ 1000 사이 숫자를 넣으세요"
            )
        if getattr(self, "gpu_used", {}).get(GPU, 0) >= 1000 and not messagebox.askyesno(
            "GPU 사용 중",
            f"GPU {GPU}번을 다른 사람이 쓰고 있어요.\n그래도 시작할까요? (느려질 수 있음 · 다른 GPU 로 바꾸면 안 돼요)",
        ):
            return
        if not (config.MODELS_DIR / f"{model}.pt").exists():
            return messagebox.showerror("출발 모델 없음", f"models/{model}.pt 가 없습니다")
        arch = model
        if model == "my_best":  # 이어서 학습: 물체 목록이 같아야 함
            if not config.MY_LABELS.exists():
                return messagebox.showerror(
                    "이어서 학습 불가", "models/my_best.labels.json 이 없어요"
                )
            info = json.loads(config.MY_LABELS.read_text(encoding="utf-8"))
            now = [
                n.strip()
                for n in (config.DATASET_DIR / "classes.txt")
                .read_text(encoding="utf-8")
                .splitlines()
                if n.strip()
            ]
            if info.get("names") != now:
                return messagebox.showerror(
                    "이어서 학습 불가",
                    f"물체 목록이 달라요\n지난번: {info.get('names')}\n지금: {now}\n→ yolo11s 에서 새로 학습하세요",
                )
            arch = info.get("arch", "")
            if not re.fullmatch(r"yolo11[ns]|yolov8s", arch):
                return messagebox.showerror(
                    "이어서 학습 불가", f"지난번 모델 종류를 알 수 없어요: {arch}"
                )
        name = time.strftime("run_%m%d_%H%M")
        stop_txt = f"{patience}바퀴 동안 안 오르면 멈춤" if patience else "일찍 멈추기 끔"
        if not messagebox.askyesno(
            "시작 확인",
            f"GPU {GPU}번 · {model} · {epochs}바퀴 · batch {batch}\n{stop_txt}\n\n"
            "사진을 서버로 보내고 학습을 시작할까요?",
        ):
            return
        self.busy = True
        self.update_buttons()
        self.say(f"사진 묶는 중 … ({name})")
        start_cmd = (
            f"cd ~/{REMOTE} && mkdir -p runs && echo {name} > current_run && "
            f"tmux new-session -d -s {TMUX} "
            f"'CUDA_VISIBLE_DEVICES={GPU} {PY} train_remote.py --model {model} --arch {arch} --epochs {epochs} "
            f"--patience {patience} --batch {batch} --name {name} 2>&1 | tee runs/{name}.log'"
        )

        def work():
            data = make_upload(model)
            self.root.after(0, lambda: self.say(f"서버로 보내는 중 … {len(data) / 1e6:.0f} MB"))
            err = send_chunked(data, say=lambda t: self.root.after(0, lambda: self.say(t)))
            if err:
                return err
            ok, _, err = ssh(start_cmd)
            return None if ok else f"시작 실패: {err}"

        def done(r):
            self.busy = False
            if r:
                self.say(str(r))
                messagebox.showerror("실패", str(r)[:400])
            else:
                self.run_name = name
                self.say("학습 시작! 이 창을 닫아도 서버에서 계속 돌아요.")
            self.refresh()

        self.bg(work, done)

    def stop(self):
        if messagebox.askyesno(
            "멈추기", "학습을 멈출까요? (그때까지 가장 좋았던 결과는 가져올 수 있어요)"
        ):
            self.bg(
                lambda: ssh(f"tmux send-keys -t {TMUX} C-c"),
                lambda r: (self.say("멈춤 신호 보냄"), self.refresh()),
            )

    # 진행 상황 (5초마다)
    def poll(self):
        if self.run_name:
            n = self.run_name
            q = (
                f"cd ~/{REMOTE}/runs && cat {n}/status.json 2>/dev/null; echo; echo ---; "
                f"cat {n}/results.csv 2>/dev/null; echo ---; tmux has-session -t {TMUX} 2>/dev/null && echo RUNNING; true"
            )  # 끝난 학습도 '성공'으로
            self.bg(lambda: ssh(q, timeout=20), self.show_progress)
        self.root.after(5000, self.poll)

    def show_progress(self, r):
        if isinstance(r, Exception) or not r[0]:
            return
        st_txt, res_txt, run_txt = r[1].decode("utf-8", "replace").split("---")
        try:
            st = json.loads(st_txt.strip() or "{}")
        except json.JSONDecodeError:
            st = {}
        rows = list(
            csv.reader(io.StringIO(res_txt.strip()))
        )  # 바퀴마다 한 줄 (GPU 둘 다 쓸 때도 정확)
        epoch, m50, m5095 = st.get("epoch", 0), st.get("map50", 0), st.get("map50_95", 0)
        if len(rows) > 1:
            head = [h.strip() for h in rows[0]]
            last = dict(zip(head, (v.strip() for v in rows[-1]), strict=False))
            epoch = int(float(last.get("epoch", epoch)))
            i50, i95 = head.index("metrics/mAP50(B)"), head.index("metrics/mAP50-95(B)")
            best = max(rows[1:], key=lambda r: float(r[i95]))  # best.pt 를 고르는 기준과 비슷하게
            m50, m5095 = float(best[i50]), float(best[i95])
        total = st.get("epochs", 0) or 1
        state = st.get("state", "?")
        self.prog["value"] = 100 if state == "완료" else 100 * epoch / total
        if state in ("학습 중", "채점 중") and "RUNNING" not in run_txt:
            state = "꺼짐 (서버에서 멈춘 듯 — 로그 확인)"
        text = f"{self.run_name}: {state}  |  {epoch}/{total} 바퀴  |  최고 점수 mAP50 {m50:.2f}  mAP50-95 {m5095:.2f}"
        if state == "완료" and epoch < total:
            text += f"\n(점수가 더 오르지 않아 {epoch}바퀴에서 일찍 멈춤 — 정상이에요)"
        if st.get("error"):
            text += f"\n오류: {st['error'][:150]}"
        if text != self.status.get():
            self.status.set(text)
            if state in ("완료", "멈춤", "오류") and self.run_name not in self.announced:
                self.announced.add(self.run_name)  # 같은 안내를 여러 번 하지 않게
                self.announce(state, st)
        was = getattr(self, "running", False)
        self.running = "RUNNING" in run_txt
        if was != self.running:
            self.update_buttons()

    def announce(self, state, st):
        """학습이 끝났을 때 한 번만: 물체별 점수 · 메모리 부족 안내."""
        if state == "오류":
            if st.get("oom"):  # GPU 메모리 부족 → batch 줄이기 (GPU 바꾸기 X)
                b = st.get("batch", 16)
                tip = f"GPU 메모리가 모자라요.\n'한 번에 볼 사진 수(batch)' 를 {b} → {max(4, b // 2)} 로 줄여서 다시 시작하세요.\n(다른 GPU 로 바꾸면 안 돼요 — 팀 규칙)"
                self.say(tip.replace("\n", " "))
                messagebox.showwarning("메모리 부족", tip)
            else:
                self.say("오류로 멈췄어요. 위 '오류:' 내용을 확인하세요.")
            return
        self.say(f"{state}! '④ 결과 가져오기' 를 누르세요")
        pc = st.get("per_class")
        if pc:
            good = st.get("good", 0.8)
            self.say(f"물체별 점수 (mAP50, {good} 이상이면 쓸 만함):")
            if st.get("epochs", 0) < 50:  # 시험 학습은 원래 점수가 낮음 → 사진 탓으로 오해하지 않게
                self.say("   (바퀴 수가 적은 시험 학습이라 점수가 낮은 게 정상이에요)")
            for name, v in pc.items():
                self.say(
                    f"   {name:10s} {v:.2f}  "
                    + ("✓" if v >= good else "← 이 물체 사진을 더 찍어서 다시 학습")
                )
            self.say("'⑤ 확인 사진 보기' 로 상자가 잘 맞는지 눈으로도 확인해 보세요")

    # ⑤ 시험 사진에 상자를 그린 것 받아 오기
    def fetch_check(self):
        n = self.run_name
        out = config.ROOT / "runs" / "gpu_check" / n
        self.busy = True
        self.update_buttons()
        self.say("확인 사진 받는 중 …")

        def work():
            ok, data, err = ssh(
                f"cd ~/{REMOTE}/runs/{n} && test -d check && tar cf - check", timeout=300
            )
            if not ok or not data:
                return "확인 사진이 아직 없어요 — 학습이 '완료' 된 뒤 누르세요"
            out.mkdir(parents=True, exist_ok=True)
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                for mem in tar.getmembers():  # 사진 파일만, 폴더 밖으로 못 나가게 이름만 씀
                    if mem.isfile() and mem.name.lower().endswith((".jpg", ".png")):
                        (out / Path(mem.name).name).write_bytes(tar.extractfile(mem).read())
            return len(list(out.glob("*")))

        def done(r):
            self.busy = False
            self.update_buttons()
            if isinstance(r, int):
                self.say(f"{r}장 받음 → {out}")
                import os

                os.startfile(out)  # 탐색기로 폴더 열기
            else:
                self.say(str(r))

        self.bg(work, done)

    # ④ 결과 가져오기
    def fetch(self):
        n = self.run_name
        self.busy = True
        self.update_buttons()
        self.say(f"{n} 결과 받는 중 …")

        def work():
            ok, pt, err = ssh(f"cat ~/{REMOTE}/runs/{n}/weights/best.pt", timeout=300)
            if not ok or len(pt) < 1000:
                return "결과 파일(best.pt)이 아직 없어요 — 1바퀴 이상 끝난 뒤 다시 누르세요"
            ok, st, _ = ssh(f"cat ~/{REMOTE}/runs/{n}/status.json")
            st = json.loads(st or b"{}")
            m = config.MODELS_DIR
            if config.MY_MODEL_PT.exists():  # 예전 결과는 지우지 않고 보관
                bk = m / "backup"
                bk.mkdir(exist_ok=True)
                stamp = time.strftime("%m%d_%H%M%S")
                shutil.copy2(config.MY_MODEL_PT, bk / f"my_best_{stamp}.pt")
                if config.MY_LABELS.exists():
                    shutil.copy2(config.MY_LABELS, bk / f"my_best_{stamp}.labels.json")
            config.MY_MODEL_PT.write_bytes(pt)
            arch = st.get("arch") or st.get("model", "?")  # my_best 에서 이어간 경우도 원래 종류
            config.MY_LABELS.write_text(
                json.dumps(
                    {"names": st.get("names", []), "arch": arch, "imgsz": 640},
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
            return (
                f"받음 → models/my_best.pt ({len(pt) / 1e6:.0f} MB, 예전 것은 models/backup 에 보관)",
                arch,
            )

        def done(r):
            self.busy = False
            self.update_buttons()
            if isinstance(r, tuple):
                self.say(r[0])
                if r[1] and r[1] != config.MY_BASE_NAME:
                    self.say(
                        f"주의: 출발 모델이 {r[1]} 이에요. Hailo 변환(14) 때는 MOBILE_ARM_MY_BASE={r[1]} 로 맞추세요"
                    )
                messagebox.showinfo(
                    "완료",
                    r[0] + "\n확인 (mobile_arm 폴더의 PowerShell 에서):\n"
                    ".\\.venv\\Scripts\\python.exe scripts\\06_camera_detect.py\n"
                    "(그냥 'python' 이라고 치면 학습 도구가 없는 다른 파이썬이 열려요)",
                )
            else:
                self.say(str(r))

        self.bg(work, done)


if __name__ == "__main__":
    if not HOST:  # 공개 저장소에는 서버 주소를 적지 않음 → 각자 PC 환경변수로 넣기
        sys.exit(
            "GPU 서버 주소가 없어요. PowerShell 에서 한 번만 실행:\n"
            '  setx MOBILE_ARM_GPU_HOST "계정@서버주소"   (그다음 창을 새로 열기)'
        )
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+@[A-Za-z0-9_.\-]+", HOST):
        sys.exit(f"config.GPU_HOST 형식이 이상함: {HOST}")
    root = tk.Tk()
    App(root)
    root.mainloop()
