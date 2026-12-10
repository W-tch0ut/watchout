"""adb로 워치 수집 기록을 켜고 끄고, 파일을 꺼낸다 (#236).

워치 WatchOut 도구 앱의 받는 곳(CollectReceiver)에 방송을 보낸다:

    adb -s <serial> shell "am broadcast --include-stopped-packages \
        -n com.watchout.mobile.tools/com.watchout.wear.collect.CollectReceiver \
        -a com.watchout.collect.MARK --es text '소파에 앉음'"

명령 전체를 adb 인자 하나로 넘기고, 이름표는 워치 셸용 작은따옴표로 한 번 더 감싼다.
`--include-stopped-packages`: 도구 앱을 한 번도 안 열었거나 멈춘 상태여도 받게 한다.

답은 `Broadcast completed: result=0, data="{json}"` 꼴이다(result=1이면 {"error": ...}).
adb를 실제로 부르는 함수(runner)는 바꿔 끼울 수 있어서 테스트는 가짜 adb를 쓴다.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

PACKAGE = "com.watchout.mobile.tools"
RECEIVER = f"{PACKAGE}/com.watchout.wear.collect.CollectReceiver"
ACTION_START = "com.watchout.collect.START"
ACTION_MARK = "com.watchout.collect.MARK"
ACTION_STOP = "com.watchout.collect.STOP"
ACTION_STATUS = "com.watchout.collect.STATUS"
KINDS = ("daily", "gesture", "fall")
# 워치 앱이 기록을 두는 곳 (워치 쪽과 맞춰야 함)
REMOTE_DIR_NAME = os.environ.get("WATCHOUT_COLLECT_DIR", "sessions")
REMOTE_DIR = f"/sdcard/Android/data/{PACKAGE}/files/{REMOTE_DIR_NAME}"
FILE_RE = re.compile(r"collect__([a-z]+)__(\d{8}-\d{6}(?:-\d{3})?)\.csv")
MAX_LABEL = 200
WATCH_MODELS = ("SM_R", "SM_L")  # 갤럭시 워치 (adb는 모델 이름의 '-'를 '_'로 보여 준다)
TIMEOUT_S = 15.0

# runner(argv, timeout초) → (종료 코드, 표준 출력, 표준 오류)
Runner = Callable[[list[str], float], tuple[int, str, str]]


WHITELIST_CMD = f"dumpsys deviceidle whitelist +{PACKAGE}"
BACKGROUND_HINT = (
    "워치에서 WatchOut 도구 앱을 한 번 열어 두거나, 아래 명령으로 배터리 최적화 예외를 켜세요: "
    f"adb shell {WHITELIST_CMD}"
)


class AdbError(RuntimeError):
    """화면에 그대로 보여 줄 한국어 오류"""

    fix: str | None = None  # 화면이 보여 줄 고치기 버튼 이름


class BackgroundBlocked(AdbError):
    """안드로이드 12+가 백그라운드에서 기록 서비스(포그라운드 서비스) 시작을 막음"""

    fix = "whitelist"


def is_background_block(msg: str) -> bool:
    return any(k in msg for k in ("백그라운드", "포그라운드", "deviceidle", "whitelist"))


@dataclass
class Device:
    serial: str
    state: str  # device · unauthorized · offline
    model: str = ""

    @property
    def is_watch(self) -> bool:
        m = self.model.upper().replace("-", "_")
        return m.startswith(WATCH_MODELS)

    def to_dict(self) -> dict:
        return {
            "serial": self.serial,
            "state": self.state,
            "model": self.model,
            "is_watch": self.is_watch,
        }


# ── adb 찾기 ──
def find_adb(env: dict | None = None, exists=os.path.isfile, which=shutil.which) -> str | None:
    """ANDROID_HOME → ANDROID_SDK_ROOT → C:/Android/Sdk → 사용자 SDK → PATH 순서로 찾는다."""
    env = os.environ if env is None else env
    exe = "adb.exe" if os.name == "nt" else "adb"
    places = []
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if env.get(key):
            places.append(Path(env[key]) / "platform-tools" / exe)
    places.append(Path("C:/Android/Sdk/platform-tools/adb.exe"))
    if env.get("LOCALAPPDATA"):
        places.append(Path(env["LOCALAPPDATA"]) / "Android" / "Sdk" / "platform-tools" / exe)
    for p in places:
        if exists(str(p)):
            return str(p)
    return which("adb")


def subprocess_runner(argv: list[str], timeout: float) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as e:
        raise AdbError(f"adb가 {timeout:.0f}초 안에 답하지 않았어요") from e
    except OSError as e:
        raise AdbError(f"adb를 실행하지 못했어요: {e}") from e
    return p.returncode, p.stdout or "", p.stderr or ""


# ── 글자 다루기 ──
def clean_label(text: str) -> str:
    """이름표 글자 정리: 줄바꿈·제어 문자·쉼표(CSV 칸 나눔)는 띄어쓰기로, 200자까지"""
    s = "".join(" " if (ord(c) < 32 or ord(c) == 127 or c == ",") else c for c in str(text))
    s = " ".join(s.split())[:MAX_LABEL].strip()
    if not s:
        raise AdbError("이름표가 비었어요")
    return s


def shell_quote(s: str) -> str:
    """워치 셸에 넘길 한 덩어리: 작은따옴표로 감싸고 안의 '는 '\\'' 로"""
    return "'" + s.replace("'", "'\\''") + "'"


def parse_devices(out: str) -> list[Device]:
    """`adb devices -l` 출력 → Device 목록"""
    devs = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith(("List of devices", "*")):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p[len("model:") :]
        devs.append(Device(parts[0], parts[1], model))
    return devs


def pick_watch(devices: list[Device], prefer: str | None = None) -> Device | None:
    """고른 기기가 있으면 그것, 없으면 연결된 워치가 하나일 때 그것"""
    ready = [d for d in devices if d.state == "device"]
    for d in ready:
        if d.serial == prefer:
            return d
    watches = [d for d in ready if d.is_watch]
    return watches[0] if len(watches) == 1 else None


@dataclass
class Broadcast:
    code: int | None  # result=
    data: dict | None
    raw: str


def parse_broadcast(out: str) -> Broadcast:
    """`Broadcast completed: result=0, data="{...}"` 읽기.

    am은 data를 큰따옴표로 감싸기만 하고 안의 따옴표는 그대로 둔다. 그래서 `data="` 뒤부터
    마지막 `}"` 까지를 JSON으로 읽는다(한국어·따옴표가 들어 있어도 된다).
    """
    k = out.find("Broadcast completed:")
    if k < 0:
        return Broadcast(None, None, out)
    tail = out[k:]
    m = re.search(r"result=(-?\d+)", tail)
    code = int(m.group(1)) if m else None
    d = tail.find('data="')
    if d < 0:
        return Broadcast(code, None, out)
    body = tail[d + len('data="') :]
    end = body.rfind('}"')
    text = body[: end + 1] if end >= 0 else body.rstrip().rstrip('"')
    data = None
    for attempt in (text, text.replace('\\"', '"')):
        try:
            v = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(v, dict):
            data = v
            break
    return Broadcast(code, data, out)


def newest_file(names: list[str], kind: str | None = None) -> str | None:
    """collect__<종류>__<시각>.csv 중 시각이 가장 늦은 것"""
    best = None
    for n in names:
        m = FILE_RE.fullmatch(n.strip())
        if not m or (kind and m.group(1) != kind):
            continue
        if best is None or m.group(2) > best[0]:
            best = (m.group(2), n.strip())
    return best[1] if best else None


class Adb:
    def __init__(self, path: str | None = None, runner: Runner | None = None, find=find_adb):
        self.path = path if path is not None else find()
        self.runner = runner or subprocess_runner

    def _run(self, args: list[str], timeout: float = TIMEOUT_S) -> str:
        if not self.path:
            raise AdbError(
                "adb를 찾지 못했어요. Android SDK platform-tools를 설치하거나 "
                "ANDROID_HOME을 정해 주세요"
            )
        code, out, err = self.runner([self.path, *args], timeout)
        if code != 0:
            msg = (err or out).strip().splitlines()
            raise AdbError("adb 오류: " + (msg[-1] if msg else f"종료 코드 {code}"))
        return out

    def devices(self) -> list[Device]:
        return parse_devices(self._run(["devices", "-l"]))

    def shell(self, serial: str, command: str, timeout: float = TIMEOUT_S) -> str:
        return self._run(["-s", serial, "shell", command], timeout)

    def installed(self, serial: str) -> bool:
        out = self.shell(serial, f"pm list packages {PACKAGE}")
        return any(line.strip() == f"package:{PACKAGE}" for line in out.splitlines())

    def broadcast(self, serial: str, action: str, extras: dict[str, str] | None = None) -> dict:
        cmd = f"am broadcast --include-stopped-packages -n {RECEIVER} -a {action}"
        for k, v in (extras or {}).items():
            cmd += f" --es {k} {shell_quote(v)}"
        b = parse_broadcast(self.shell(serial, cmd))
        if b.data is None:
            if b.code is None:
                raise AdbError("워치가 방송에 답하지 않았어요: " + b.raw.strip()[-200:])
            if not self.installed(serial):
                raise AdbError("워치에 WatchOut 도구 앱이 없어요 (:wear:installToolsDebug)")
            raise AdbError("워치 도구 앱에 수집 받는 곳이 없어요. 도구 앱을 새로 설치해 주세요")
        if b.code != 0 or "error" in b.data:
            msg = str(b.data.get("error", f"result={b.code}"))
            if is_background_block(msg):
                raise BackgroundBlocked(f"워치: {msg}\n{BACKGROUND_HINT}")
            raise AdbError("워치: " + msg)
        return b.data

    def start(self, serial: str, kind: str) -> dict:
        if kind not in KINDS:
            raise AdbError(f"모르는 종류: {kind}")
        data = self.broadcast(serial, ACTION_START, {"kind": kind})
        # 이미 기록 중이면 워치는 새로 시작하지 않고 지금 상태를 돌려준다
        if data.get("recording") and data.get("kind") not in (None, kind):
            raise AdbError(f"워치가 이미 {data.get('kind')} 기록 중이에요. 먼저 [끝]을 눌러 주세요")
        return data

    def mark(self, serial: str, text: str) -> dict:
        return self.broadcast(serial, ACTION_MARK, {"text": clean_label(text)})

    def stop(self, serial: str) -> dict:
        return self.broadcast(serial, ACTION_STOP)

    def status(self, serial: str) -> dict:
        return self.broadcast(serial, ACTION_STATUS)

    def whitelist(self, serial: str) -> str:
        """배터리 최적화 예외 켜기. 기기 설정을 바꾸니 사람이 버튼을 눌렀을 때만 부른다"""
        return self.shell(serial, WHITELIST_CMD).strip()

    def list_files(self, serial: str) -> list[str]:
        out = self.shell(serial, f"ls {shell_quote(REMOTE_DIR)}")
        return [n.strip() for n in out.split() if FILE_RE.fullmatch(n.strip())]

    def pull(self, serial: str, name: str, local_dir: str | Path) -> Path:
        if not FILE_RE.fullmatch(name):
            raise AdbError(f"이상한 파일 이름: {name}")
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)
        dst = local_dir / name
        self._run(["-s", serial, "pull", f"{REMOTE_DIR}/{name}", str(dst)], timeout=120)
        if not dst.exists():
            raise AdbError(f"파일을 꺼내지 못했어요: {name}")
        return dst
