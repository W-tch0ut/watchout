"""라즈베리파이 끄기 · 다시 시작 화면 — 보관용 Pi(wi) 와 차 Pi(wo-pi) 를 버튼으로.

    python scripts/25_pi_power.py        (또는 mobile_arm 폴더의 '파이전원.bat' 더블클릭)

버튼:
  상태 확인   켜져 있는지(접속 가능한지) 보기 — 아무것도 바꾸지 않음
  다시 시작   껐다가 자동으로 다시 켜기 (재부팅, 1~2분) → 다시 켜질 때까지 기다려서 알려 줌
  끄기        완전히 끄기 → 다시 켜려면 Pi 전원 버튼을 누르거나 전원선을 뽑았다 꽂기

보안:
  · 비밀번호는 그때마다 물어보고, 파일·화면 기록 어디에도 저장하지 않는다 (프로그램 안에서 잠깐만 씀)
  · 처음 보는 Pi 는 '지문'(그 기계 고유 표시)을 보여 주고 맞다고 할 때만 접속 → ~/.ssh/known_hosts 에 기억
    (가짜 기계가 Pi 인 척하는 것을 막는 장치. 지문이 바뀌었다는 경고가 나오면 접속하지 말 것)
  · 주소(호스트 이름)만 data/pi_hosts.json 에 저장
"""

import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, simpledialog

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import paramiko  # noqa: E402  (SSH 로 원격 접속하는 부품)

import config  # noqa: E402

HOSTS_FILE = config.ROOT / "data" / "pi_hosts.json"  # 마지막에 쓴 주소 (비밀번호는 없음)
KNOWN_HOSTS = Path.home() / ".ssh" / "known_hosts"  # 이미 아는 기계들의 지문
BACKUP_DIR = config.ROOT / "backup"  # Pi 에서 가져온 백업 (PC 쪽)
BIG_FILE = 50 * 1024 * 1024  # 이보다 큰 파일은 백업에서 뺌 (50MB)
KEY_FILE = Path.home() / ".ssh" / "id_ed25519"  # 비밀번호 없이 들어가는 열쇠 (있으면 먼저 시도)
PIS = [  # (화면 이름, 사용자, 기본 주소, 주의 문구)
    # backup = 백업할 Pi 폴더(집 폴더 기준), stop_own = 끄기 전에 내 파이썬 프로그램을 '정중히' 멈출지
    # 주소 고르는 순서: 화면에서 저장한 값(data/pi_hosts.json) → 환경변수 → 기기 이름(.local) (#219)
    #   IP 를 코드에 적지 않는다: 공유기·보드가 바뀌면 다른 기계(예: 차)를 가리키게 된다
    {
        "id": "wi",
        "name": "보관용 Pi (wi)",
        "user": "wi",
        "host": os.environ.get("MOBILE_ARM_WI_HOST", "wi.local"),
        "warn": "",
        "backup": ["mobile_arm/data"],
        "stop_own": True,
    },
    {
        "id": "wo-pi",
        "name": "차 Pi (wo-pi)",
        "user": "wo",
        "host": os.environ.get("MOBILE_ARM_CAR_HOST", "wo-pi.local"),
        "backup": ["shared/mobile_arm/data"],
        "stop_own": False,  # 팀 공용 → 남의 프로그램은 건드리지 않음
        "warn": "팀이 같이 쓰는 차 Pi 입니다.\n"
        "· 팀 채팅에 먼저 알렸나요?\n"
        "· 차가 멈춰 있고 바퀴가 떠 있거나 안전한 곳인가요?\n"
        "· 바퀴 · 카메라 · 팀원 프로그램이 모두 같이 꺼집니다.",
    },
]


# ── 네트워크 (화면과 따로, 뒤에서 돌아감) ──────────────────────────────
# 라즈베리파이 회사가 쓰는 기기 번호(MAC 주소) 앞자리 → 이걸로 '라즈베리파이다' 를 알아본다
PI_MAC = ("B8-27-EB", "DC-A6-32", "E4-5F-01", "D8-3A-DD", "2C-CF-67", "28-CD-C1", "88-A2-9E")


def local_networks():
    """이 PC 가 붙어 있는 네트워크들 (예: 192.168.0) — 자동 주소(169.254)·자기 자신(127) 은 빼기"""
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        ips = []
    try:  # 유선 · 공유 연결(예: 192.168.137) 까지 — ipconfig 로 보충
        out = subprocess.run(
            ["ipconfig"], capture_output=True, text=True, errors="ignore", timeout=5
        ).stdout
        ips += re.findall(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", out)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted({ip.rsplit(".", 1)[0] for ip in ips if not ip.startswith(("127.", "169.254."))})


HOME_WIFI = "INTEL_5G"  # Pi 들이 붙어 있는 와이파이 (PC 도 여기에)


def wifi_name():
    """PC 가 지금 붙어 있는 와이파이 이름 (없으면 '')"""
    try:
        out = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
    return m.group(1).strip() if m else ""


def mac_table():
    """PC 가 최근 대화한 기기들의 {주소: 기기번호} (윈도우 arp -a)"""
    try:
        out = subprocess.run(
            ["arp", "-a"], capture_output=True, text=True, errors="ignore", timeout=5
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {
        ip: mac.upper().replace(":", "-")
        for ip, mac in re.findall(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F:-]{17})", out)
    }


def ssh_banner(host):
    """접속 창구(22번)의 첫인사 — 어떤 운영체제인지 짐작 (로그인하지 않음)"""
    try:
        with socket.create_connection((host, 22), timeout=2) as c:
            c.settimeout(2)
            return c.recv(80).decode(errors="ignore").strip()
    except OSError:
        return ""


def find_pis():
    """이 PC 네트워크에서 22번 창구가 열린 기기를 모두 찾고, 라즈베리파이인지 표시.
    반환: [{ip, pi(bool), banner}] — 라즈베리파이를 위로"""
    cands = [f"{net}.{k}" for net in local_networks() for k in range(1, 255)]
    with ThreadPoolExecutor(128) as ex:  # 254곳을 동시에 두드려 봄 (몇 초)
        alive = [
            ip
            for ip, ok in zip(
                cands, ex.map(lambda h: port_open(h, timeout=0.6), cands), strict=False
            )
            if ok
        ]
    macs = mac_table()
    found = [
        {"ip": ip, "pi": macs.get(ip, "")[:8] in PI_MAC, "banner": ssh_banner(ip)} for ip in alive
    ]
    return sorted(found, key=lambda f: (not f["pi"], [int(x) for x in f["ip"].split(".")]))


def port_open(host, port=22, timeout=2.0) -> bool:
    """Pi 의 접속 창구(22번)가 열려 있으면 켜져 있는 것으로 본다"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class AskHostKey(paramiko.MissingHostKeyPolicy):
    """처음 보는 기계면 지문을 보여 주고 물어본다 (ask = 화면에 물어보는 함수)"""

    def __init__(self, ask):
        self.ask = ask

    def missing_host_key(self, client, hostname, key):
        fp = key.fingerprint if hasattr(key, "fingerprint") else key.get_fingerprint().hex()
        if not self.ask(
            f"처음 접속하는 기계입니다: {hostname}\n지문: {key.get_name()} {fp}\n\n"
            f"이 Pi 가 맞나요? (모르면 '아니요')"
        ):
            raise paramiko.SSHException("사용자가 접속을 취소함")
        client.get_host_keys().add(hostname, key.get_name(), key)
        KNOWN_HOSTS.parent.mkdir(exist_ok=True)
        with open(KNOWN_HOSTS, "a", encoding="utf-8") as f:  # 다음부터는 묻지 않도록 기억
            f.write(f"{hostname} {key.get_name()} {key.get_base64()}\n")


def connect(host, user, ask_password, ask_yes):
    """SSH 접속. 열쇠 파일 → 안 되면 비밀번호. 반환: (접속, 비밀번호 또는 None)"""
    cli = paramiko.SSHClient()
    if KNOWN_HOSTS.exists():
        cli.load_host_keys(str(KNOWN_HOSTS))
    cli.set_missing_host_key_policy(AskHostKey(ask_yes))
    try:
        cli.connect(
            host,
            username=user,
            key_filename=str(KEY_FILE) if KEY_FILE.exists() else None,
            timeout=6,
            allow_agent=False,
            look_for_keys=False,
        )
        return cli, None
    except paramiko.AuthenticationException:
        pass  # 열쇠가 안 맞음 → 비밀번호로
    pw = ask_password(f"{user}@{host} 비밀번호 (저장하지 않음)")
    if not pw:
        raise paramiko.SSHException("비밀번호 입력을 취소함")
    cli.connect(host, username=user, password=pw, timeout=6, allow_agent=False, look_for_keys=False)
    return cli, pw


def run_power(cli, action, pw, ask_password, user, host):
    """sudo 로 끄기/다시 시작. 먼저 비밀번호 없이(-n) 해 보고, 필요하면 비밀번호를 sudo 에게만 넘긴다"""
    cmd = {"reboot": "systemctl reboot", "poweroff": "systemctl poweroff"}[action]
    _, out, err = cli.exec_command(f"sudo -n {cmd}", timeout=10)
    code = out.channel.recv_exit_status()
    if code == 0:
        return
    if "password" not in err.read().decode(errors="ignore").lower():
        raise RuntimeError(f"명령 실패 (코드 {code})")
    pw = pw or ask_password(f"{user}@{host} 관리자(sudo) 비밀번호 (저장하지 않음)")
    if not pw:
        raise RuntimeError("비밀번호 입력을 취소함")
    stdin, out, err = cli.exec_command(f"sudo -S -p '' {cmd}", timeout=10)
    stdin.write(pw + "\n")  # 비밀번호는 sudo 의 입력으로만 전달 (명령줄에 안 남음)
    stdin.flush()
    try:
        code = out.channel.recv_exit_status()
    except Exception:  # 꺼지면서 연결이 끊기는 것은 정상
        return
    msg = err.read().decode(errors="ignore")
    if code != 0 and ("incorrect" in msg.lower() or "sorry" in msg.lower()):
        raise RuntimeError("관리자 비밀번호가 틀렸습니다")


def run(cli, cmd, timeout=20):
    """Pi 에서 명령 하나 실행 → (코드, 출력)"""
    _, out, _ = cli.exec_command(cmd, timeout=timeout)
    text = out.read().decode(errors="ignore")
    return out.channel.recv_exit_status(), text


def list_programs(cli):
    """지금 Pi 에서 돌고 있는 내(로그인 사용자) 파이썬 프로그램들 → [(번호, 명령)]"""
    _, text = run(cli, 'pgrep -u "$(id -u)" -a -f python || true')
    out = []
    for line in text.splitlines():
        pid, _, cmd = line.partition(" ")
        if pid.isdigit() and "pgrep" not in cmd:
            out.append((int(pid), cmd.strip()))
    return out


def stop_programs(cli, pids, wait=6.0):
    """Ctrl+C 와 같은 신호(SIGINT)로 정중히 멈춤 → 프로그램이 스스로 정리 · 저장할 시간을 줌. 반환: 안 멈춘 번호"""
    if not pids:
        return []

    def alive(ids):
        _, out = run(
            cli, f"for p in {' '.join(map(str, ids))}; do kill -0 $p 2>/dev/null && echo $p; done"
        )
        return [int(x) for x in out.split()]

    left = list(pids)
    # ① Ctrl+C(SIGINT) → ② 그래도 안 멈추면 '종료해 주세요'(SIGTERM). (뒤에서 띄운 프로그램은 Ctrl+C 를 무시하기도 함)
    for sig, limit in (("INT", wait), ("TERM", 4.0)):
        run(cli, f"kill -{sig} {' '.join(map(str, left))} 2>/dev/null || true")
        t0 = time.time()
        while time.time() - t0 < limit:
            time.sleep(0.5)
            left = alive(left)
            if not left:
                return []
    return left


def backup(cli, remote_dirs, dest: Path):
    """Pi 의 폴더들을 PC 로 복사 (SFTP = SSH 로 파일 주고받기). 반환: (파일 수, 바이트, 없는 폴더, 건너뛴 큰 파일)"""
    import stat

    sftp = cli.open_sftp()
    home = sftp.normalize(".")
    n = size = 0
    missing, skipped = [], []

    def walk(rpath, lpath):
        nonlocal n, size
        for e in sftp.listdir_attr(rpath):
            r, loc = f"{rpath}/{e.filename}", lpath / e.filename
            if stat.S_ISDIR(e.st_mode):
                walk(r, loc)
            elif stat.S_ISREG(e.st_mode):
                if e.st_size > BIG_FILE:
                    skipped.append(r)
                    continue
                loc.parent.mkdir(parents=True, exist_ok=True)
                sftp.get(r, str(loc))
                n, size = n + 1, size + e.st_size

    try:
        for d in remote_dirs:
            try:
                sftp.stat(f"{home}/{d}")
            except FileNotFoundError:
                missing.append(d)
                continue
            walk(f"{home}/{d}", dest / d)
    finally:
        sftp.close()
    return n, size, missing, skipped


# ── 화면 ─────────────────────────────────────────────────────────────────
class PowerApp:
    def __init__(self, root):
        self.root = root
        root.title("라즈베리파이 전원")
        root.geometry("720x580")
        saved = self._load_hosts()
        self.rows = {}
        self.q = queue.Queue()  # 뒤쪽 일 → 화면 우편함
        big, mid = ("맑은 고딕", 13, "bold"), ("맑은 고딕", 11)
        head = tk.Frame(root)
        head.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(head, text="라즈베리파이 끄기 · 다시 시작", font=("맑은 고딕", 15, "bold")).pack(
            side="left"
        )
        self.find_btn = tk.Button(
            head, text="🔍 Pi 찾기", font=mid, bg="#ddeeff", command=self.find
        )
        self.find_btn.pack(side="right")
        self.wifi_lbl = tk.Label(root, font=mid, anchor="w")  # PC 와이파이 이름 (다르면 빨간 경고)
        self.wifi_lbl.pack(fill="x", padx=14)
        self._show_wifi()
        for pi in PIS:
            box = tk.LabelFrame(root, text=pi["name"], font=big, padx=10, pady=8)
            box.pack(fill="x", padx=12, pady=6)
            top = tk.Frame(box)
            top.pack(fill="x")
            tk.Label(top, text=f"주소  {pi['user']}@", font=mid).pack(side="left")
            host = tk.Entry(top, font=mid, width=22)
            host.insert(0, saved.get(pi["id"], pi["host"]))
            host.pack(side="left")
            light = tk.Label(top, text="●", font=("맑은 고딕", 16), fg="#999")
            light.pack(side="left", padx=(12, 2))
            status = tk.Label(top, text="확인 전", font=mid, anchor="w")
            status.pack(side="left", fill="x", expand=True)
            btns = tk.Frame(box)
            btns.pack(fill="x", pady=(8, 0))
            row = {"pi": pi, "host": host, "light": light, "status": status, "btns": []}
            row["auto"] = tk.BooleanVar(value=True)  # 끄기 · 다시 시작 전에 자동 백업
            for text, act, bg in (
                ("상태 확인", "check", "#eeeeee"),
                ("💾 지금 백업", "backup", "#e2f0d9"),
                ("🔄 다시 시작", "reboot", "#fff2cc"),
                ("⏻ 끄기", "poweroff", "#ffd6d6"),
            ):
                b = tk.Button(
                    btns, text=text, font=mid, bg=bg, command=lambda r=row, a=act: self.start(r, a)
                )
                b.pack(side="left", expand=True, fill="x", padx=2)
                row["btns"].append(b)
            tk.Checkbutton(
                box,
                text=f"끄기 · 다시 시작 전에 자동 저장 (Pi 의 {', '.join(pi['backup'])} → PC 백업)",
                variable=row["auto"],
                font=("맑은 고딕", 10),
            ).pack(anchor="w", pady=(4, 0))
            self.rows[pi["id"]] = row
        tk.Label(
            root,
            text="· '끄기' 후 다시 켜려면 Pi 의 전원 버튼을 누르거나 전원선을 뽑았다 꽂으세요.\n"
            "· 비밀번호는 저장하지 않습니다. 처음 보는 Pi 는 지문을 확인합니다.\n"
            "· 끄기 전 자동 저장: 백업 → 내 프로그램 정중히 멈춤(보관용 Pi 만) → 디스크에 쓰기(sync)\n"
            f"· 백업 위치: {BACKUP_DIR}",
            font=("맑은 고딕", 9),
            fg="#666",
            justify="left",
        ).pack(anchor="w", padx=14, pady=(6, 0))
        self._pump()
        for row in self.rows.values():  # 켜자마자 상태 한 번 확인
            self.start(row, "check")

    def _show_wifi(self):
        name = wifi_name()
        ok = name == HOME_WIFI
        self.wifi_lbl.config(
            text=f"PC 와이파이: {name or '연결 안 됨'}"
            + ("  ✔" if ok else f"   ⚠ {HOME_WIFI} 로 바꿔 주세요"),
            fg="#1a1" if ok else "#d00",
        )
        self.root.after(5000, self._show_wifi)  # 5초마다 다시 확인

    # ── Pi 찾기 ──
    def find(self):
        self.find_btn.config(state="disabled", text="찾는 중… (몇 초)")
        threading.Thread(target=lambda: self.ui(self._show_found, find_pis()), daemon=True).start()

    def _show_found(self, found):
        self.find_btn.config(state="normal", text="🔍 Pi 찾기")
        win = tk.Toplevel(self.root)
        win.title("찾은 기기")
        win.geometry(f"+{self.root.winfo_rootx() + 40}+{self.root.winfo_rooty() + 60}")
        mid = ("맑은 고딕", 11)
        if not found:
            tk.Label(
                win,
                text="접속 창구가 열린 기기를 못 찾았습니다.\nPi 가 켜졌는지, 이 PC 와 같은 와이파이인지 확인해 주세요.",
                font=mid,
                padx=16,
                pady=16,
            ).pack()
            return
        tk.Label(
            win, text="주소를 넣을 칸을 고르세요 (🍓 = 라즈베리파이)", font=mid, padx=10, pady=6
        ).pack(anchor="w")
        for f in found:
            row = tk.Frame(win, padx=10, pady=3)
            row.pack(fill="x")
            os_hint = f["banner"].split(" ", 1)[1] if " " in f["banner"] else f["banner"]
            tk.Label(
                row,
                text=f"{'🍓' if f['pi'] else '  '} {f['ip']:<15} {os_hint[:28]}",
                font=("Consolas", 11),
                width=48,
                anchor="w",
            ).pack(side="left")
            for r in self.rows.values():
                tk.Button(
                    row,
                    text=f"→ {r['pi']['name'].split(' (')[0]}",
                    font=("맑은 고딕", 10),
                    command=lambda ip=f["ip"], r=r, w=win: self._use(ip, r, w),
                ).pack(side="left", padx=2)

    def _use(self, ip, row, win):
        row["host"].delete(0, "end")
        row["host"].insert(0, ip)
        win.destroy()
        self._save_hosts()
        self.start(row, "check")

    def _load_hosts(self):
        try:
            return json.loads(HOSTS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_hosts(self):
        data = {k: r["host"].get().strip() for k, r in self.rows.items()}
        HOSTS_FILE.parent.mkdir(exist_ok=True)
        HOSTS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # 뒤에서 도는 일은 화면을 직접 못 건드림 → '우편함'(queue)에 넣으면 화면이 0.1초마다 꺼내서 처리
    def ui(self, fn, *a):
        self.q.put((fn, a))

    def _pump(self):
        while not self.q.empty():
            fn, a = self.q.get_nowait()
            fn(*a)
        self.root.after(100, self._pump)

    def ask_on_ui(self, fn):
        """뒤쪽 일에서 화면에 질문하고 답을 기다린다"""
        box, done = {}, threading.Event()

        def go():
            box["v"] = fn()
            done.set()

        self.ui(go)
        done.wait()
        return box["v"]

    def set_status(self, row, text, color):
        row["status"].config(text=text)
        row["light"].config(fg=color)

    def busy(self, row, on):
        for b in row["btns"]:
            b.config(state="disabled" if on else "normal")

    # ── 버튼 ──
    def start(self, row, action):
        host = row["host"].get().strip()
        if not host:
            return
        self._save_hosts()
        row["auto_now"] = row["auto"].get()  # 체크 상태는 화면 쪽에서 미리 읽어 둠
        self.busy(row, True)
        threading.Thread(target=self._work, args=(row, action, host), daemon=True).start()

    def _work(self, row, action, host):
        pi = row["pi"]
        try:
            self.ui(self.set_status, row, "확인 중…", "#999")
            if not port_open(host):
                self.ui(
                    self.set_status,
                    row,
                    "이 주소에 없음 → 위의 '🔍 Pi 찾기' 를 눌러 보세요",
                    "#d00",
                )
                return
            if action == "check":
                self.ui(self.set_status, row, "켜져 있음 (접속 가능)", "#1a1")
                return
            ask_pw = lambda prompt: self.ask_on_ui(  # noqa: E731
                lambda: simpledialog.askstring("비밀번호", prompt, show="*", parent=self.root)
            )
            ask_yes = lambda msg: self.ask_on_ui(  # noqa: E731
                lambda: messagebox.askyesno("처음 보는 기계", msg, parent=self.root)
            )
            self.ui(self.set_status, row, "접속 중…", "#999")
            cli, pw = connect(host, pi["user"], ask_pw, ask_yes)
            try:
                if action == "backup":
                    self._do_backup(row, cli)
                    return
                if not self._prepare(row, cli, action, host):  # 확인 + 자동 저장
                    self.ui(self.set_status, row, "취소함 (그대로 켜져 있음)", "#1a1")
                    return
                self.ui(self.set_status, row, "끄라고 보내는 중…", "#e90")
                run_power(cli, action, pw, ask_pw, pi["user"], host)
            finally:
                cli.close()
                pw = None  # 비밀번호 바로 버리기
            self._wait_power(row, host, action)
        except paramiko.BadHostKeyException:  # 지문이 예전과 다름 = 위험 신호
            self.ui(
                self.set_status,
                row,
                "⚠ 지문이 예전과 다릅니다 — 접속 안 함 (Pi 를 새로 깔았는지 확인)",
                "#d00",
            )
        except Exception as e:  # 실패 이유를 화면에 (자세한 건 검은 창에)
            import traceback

            traceback.print_exc()
            self.ui(self.set_status, row, f"실패: {e}", "#d00")
        finally:
            self.ui(self.busy, row, False)

    def _do_backup(self, row, cli):
        pi = row["pi"]
        dest = BACKUP_DIR / pi["id"] / time.strftime("%Y%m%d_%H%M%S")
        self.ui(self.set_status, row, "백업 중…", "#e90")
        n, size, missing, skipped = backup(cli, pi["backup"], dest)
        note = (f" · 없는 폴더: {', '.join(missing)}" if missing else "") + (
            f" · 큰 파일 {len(skipped)}개 뺌" if skipped else ""
        )
        self.ui(
            self.set_status, row, f"백업 완료 ✔ {n}개 파일 ({size / 1024:.0f} KB){note}", "#1a1"
        )
        return dest, n

    def _prepare(self, row, cli, action, host):
        """끄기 전 자동 저장. 먼저 돌고 있는 프로그램을 보여 주고 확인받는다. False = 취소"""
        pi = row["pi"]
        word = "다시 시작" if action == "reboot" else "끄기"
        self.ui(self.set_status, row, "돌고 있는 프로그램 확인 중…", "#999")
        progs = list_programs(cli)
        lines = "\n".join(f"  · {cmd[:70]}" for _, cmd in progs[:8]) or "  (없음)"
        how = (
            "→ Ctrl+C 처럼 정중히 멈춰서 스스로 정리 · 저장하게 한 뒤 끕니다"
            if pi["stop_own"]
            else "→ 팀 공용이라 건드리지 않습니다. 필요하면 먼저 직접 멈춰 주세요"
        )
        auto = "켜짐 (" + ", ".join(pi["backup"]) + " → PC)" if row["auto_now"] else "꺼짐"
        extra = (
            "\n\n다시 켜려면 Pi 전원 버튼이나 전원선을 직접 다뤄야 합니다."
            if action == "poweroff"
            else ""
        )
        warn = f"\n\n{pi['warn']}" if pi["warn"] else ""
        msg = (
            f"{pi['user']}@{host} 를 {word} 할까요?\n\n"
            f"돌고 있는 내 파이썬 프로그램:\n{lines}\n{how}\n\n"
            f"자동 백업: {auto}\n"
            f"에디터에서 저장 안 한 글은 자동 저장되지 않으니, Pi 화면에서 직접 저장해 주세요.{extra}{warn}"
        )
        if not self.ask_on_ui(
            lambda: messagebox.askyesno(
                f"{pi['name']} {word}", msg, icon="warning", parent=self.root
            )
        ):
            return False
        if row["auto_now"]:  # ① 백업
            self._do_backup(row, cli)
        if pi["stop_own"] and progs:  # ② 내 프로그램 정중히 멈추기
            self.ui(self.set_status, row, f"프로그램 {len(progs)}개 정리 중…", "#e90")
            left = stop_programs(cli, [pid for pid, _ in progs])
            if left and not self.ask_on_ui(
                lambda: messagebox.askyesno(
                    "아직 안 멈춘 프로그램",
                    f"프로그램 {len(left)}개가 6초 안에 안 멈췄습니다.\n그래도 {word} 할까요?",
                    parent=self.root,
                )
            ):
                return False
        self.ui(
            self.set_status, row, "디스크에 쓰는 중 (sync)…", "#e90"
        )  # ③ 메모리에 있던 내용을 디스크로
        run(cli, "sync", timeout=60)
        return True

    def _wait_power(self, row, host, action):
        """꺼질 때까지 → (다시 시작이면) 다시 켜질 때까지 기다리며 화면에 알림"""
        t0 = time.time()
        while port_open(host, timeout=1.5) and time.time() - t0 < 60:
            self.ui(self.set_status, row, f"끄는 중… {time.time() - t0:.0f}초", "#e90")
            time.sleep(2)
        if action == "poweroff":
            self.ui(
                self.set_status,
                row,
                "꺼졌습니다 ✔  (초록불 깜빡임이 멈추면 전원선을 뽑아도 됨)",
                "#555",
            )
            return
        while time.time() - t0 < 240:
            self.ui(self.set_status, row, f"다시 켜지는 중… {time.time() - t0:.0f}초", "#e90")
            if port_open(host, timeout=2):
                self.ui(
                    self.set_status, row, f"다시 켜졌습니다 ✔ ({time.time() - t0:.0f}초)", "#1a1"
                )
                return
            time.sleep(3)
        self.ui(
            self.set_status, row, "4분이 지나도 안 켜짐 — Pi 의 불빛 · 전원을 확인해 주세요", "#d00"
        )


def main():
    root = tk.Tk()
    PowerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
