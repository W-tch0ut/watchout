"""데이터 모으기 웹 화면 (#236). 이 PC(127.0.0.1)에서만 연다.

    python -m tools.collect [--port 8765]

화면(page.html) 하나와 JSON 주소들:

    GET  /                화면
    GET  /api/devices     adb 기기 목록, 고른 워치
    POST /api/select      {"serial"} 워치 고르기
    GET  /api/status      워치 기록 상태(STATUS) + 이 화면에서 보낸 이름표
    GET  /api/presets     종류별 빠른 이름표
    POST /api/start       {"kind": "daily"|"gesture"|"fall"}
    POST /api/mark        {"text"}
    POST /api/stop        기록 끝 → 파일 꺼내기 → 맞추기 결과
    POST /api/review      {"file"?} 기록 꺼내서(없으면 마지막 것) 맞추기 결과
    POST /api/save        {"file", "items": [...]} 확인한 이름표 저장
    POST /api/whitelist   배터리 최적화 예외 켜기 (사람이 버튼을 눌렀을 때만)

오류 답은 {"ok": false, "error": "...", "fix": "whitelist"?}.
fix가 있으면 화면이 고치기 버튼을 보인다.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tools.collect import align as al
from tools.collect import store
from tools.collect.adb import FILE_RE, Adb, AdbError, Device, newest_file, pick_watch
from tools.collect.session import read_session

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
PAGE = Path(__file__).with_name("page.html")
MAX_BODY = 2_000_000

# 빠른 이름표. 제스처는 앱의 제스처 이름 후보(GesturePresets)와 낙상 취소 동작
QUICK_LABELS = {
    "fall": ["앞으로 넘어짐", "뒤로 넘어짐", "옆으로 넘어짐", "주저앉음", "의자에서 미끄러짐"],
    "daily": [
        "박수",
        "털썩 앉기",
        "침대에 눕기",
        "책상 치기",
        "물건 내려놓기",
        "걷기",
        "팔 휘두르기",
    ],
    "gesture": [
        "부르기",
        "멈춰",
        "따라와",
        "왼쪽으로",
        "오른쪽으로",
        "휴대폰 가져와",
        "내 제스처 1",
        "내 제스처 2",
        "손목 두 번 돌리기",
    ],
}


def _base(name: str) -> str:
    return str(name).replace("\\", "/").rsplit("/", 1)[-1]


class CollectApp:
    """화면 뒤의 일. 화면 요청마다 한 번에 하나씩(adb를 겹쳐 부르지 않게)."""

    def __init__(self, adb: Adb, root: str | Path = store.DEFAULT_ROOT):
        self.adb = adb
        self.root = store.check_root(Path(root))
        self.incoming = self.root / "incoming"  # 꺼낸 기록 (data/ 안)
        self.serial: str | None = None
        self.sent: list[dict] = []
        self.sent_file: str | None = None  # self.sent가 어느 기록의 이름표인가
        self.reviews: dict[str, tuple[Path, str]] = {}
        self.lock = threading.Lock()

    # ── 기기 ──
    def devices(self) -> dict:
        if not self.adb.path:
            return {"adb": None, "devices": [], "selected": None, "error": _no_adb()}
        devs = self.adb.devices()
        current = pick_watch(devs, self.serial)
        if current is not None:
            self.serial = current.serial
        elif self.serial not in [d.serial for d in devs]:
            self.serial = None
        return {
            "adb": self.adb.path,
            "devices": [d.to_dict() for d in devs],
            "selected": self.serial,
        }

    def select(self, serial: str) -> dict:
        devs = self.adb.devices()
        d = next((d for d in devs if d.serial == serial), None)
        if d is None:
            raise AdbError(f"연결된 기기에 없어요: {serial}")
        if d.state != "device":
            raise AdbError(_state_msg(d))
        self.serial = serial
        return {"selected": serial}

    def _need(self) -> str:
        if self.serial is None:
            self.devices()
        if self.serial is None:
            raise AdbError("워치를 찾지 못했어요. 워치를 adb로 연결하고 위에서 골라 주세요")
        return self.serial

    # ── 기록 ──
    def status(self) -> dict:
        serial = self._need()
        data = self.adb.status(serial)
        self._follow(data)
        return {"serial": serial, "watch": data, "sent": self.sent}

    def _follow(self, data: dict) -> None:
        """기록 파일이 바뀌었으면(새 기록) 보낸 이름표 목록을 비운다"""
        f = data.get("file")
        if data.get("recording") and f and f != self.sent_file:
            self.sent, self.sent_file = [], f

    def start(self, kind: str) -> dict:
        data = self.adb.start(self._need(), kind)
        self._follow(data)
        return {"watch": data, "sent": self.sent}

    def mark(self, text: str) -> dict:
        data = self.adb.mark(self._need(), text)
        self._follow(data)
        self.sent.append({"t_ms": int(time.time() * 1000), "text": str(text).strip()})
        return {"watch": data, "sent": self.sent}

    def stop(self) -> dict:
        serial = self._need()
        data = self.adb.stop(serial)
        name = data.get("file") or data.get("last_file")
        out = {"watch": data}
        try:
            out["review"] = self.review(name)
        except AdbError as e:
            out["review_error"] = str(e)
        return out

    def review(self, name: str | None = None) -> dict:
        serial = self._need()
        if not name:
            st = self.adb.status(serial)
            name = st.get("file") if not st.get("recording") else None
            name = name or st.get("last_file") or newest_file(self.adb.list_files(serial))
        if not name:
            raise AdbError("워치에 수집 기록(collect__*.csv)이 없어요")
        name = _base(name)
        if not FILE_RE.fullmatch(name):
            raise AdbError(f"이상한 파일 이름: {name}")
        path = self.adb.pull(serial, name, self.incoming)
        return self.review_file(path)

    def review_file(self, path: Path) -> dict:
        s = read_session(path)
        m = FILE_RE.fullmatch(path.name)
        kind = s.kind or (m.group(1) if m else "") or "daily"
        results = al.align(s, kind)
        marks = []
        for r in results:
            d = r.to_dict()
            d["plot"] = al.series(s, r.lo_ms, r.hi_ms)
            marks.append(d)
        self.reviews[path.name] = (path, kind)
        return {
            "file": path.name,
            "kind": kind,
            "hand": s.hand,
            "seconds": round(len(s) / al.FS, 1),
            "marks": marks,
            "raw_marks": len(s.marks),
        }

    def whitelist(self) -> dict:
        return {"output": self.adb.whitelist(self._need())}

    def save(self, file: str, items: list[dict]) -> dict:
        if file not in self.reviews:
            raise AdbError("먼저 기록을 꺼내서 맞춰 보세요")
        path, kind = self.reviews[file]
        if not isinstance(items, list):
            raise ValueError("items가 목록이 아니에요")
        out = store.save(path, kind, items, root=self.root)
        n = sum(1 for i in items if i.get("accepted"))
        return {"folder": str(out), "accepted": n, "total": len(items)}


def _no_adb() -> str:
    return "adb를 찾지 못했어요. Android SDK platform-tools를 설치하거나 ANDROID_HOME을 정해 주세요"


def _state_msg(d: Device) -> str:
    if d.state == "unauthorized":
        return f"{d.serial}: 워치에서 USB/무선 디버깅 허용을 눌러 주세요"
    return f"{d.serial}: 기기 상태가 {d.state}예요"


class Handler(BaseHTTPRequestHandler):
    server_version = "WatchOutCollect/1"

    @property
    def app(self) -> CollectApp:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, format, *args):  # noqa: A002 - 부모 이름 그대로
        pass  # 이름표 글자를 콘솔에 남기지 않는다

    def _host_ok(self) -> bool:
        # 다른 사이트가 이 주소로 요청을 보내는 것(DNS rebinding)을 막는다
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _same_origin_json(self) -> bool:
        """POST는 이 화면에서 보낸 JSON만 받는다 (CSRF 막기).

        다른 웹 페이지가 녹화 시작·멈춤, 배터리 허용 등을 몰래 시키지 못하게 한다.
        Host만 보면 다른 사이트 페이지가 127.0.0.1로 보내는 요청은 막지 못한다.

        - Origin이 있으면 이 서버 주소(http://{Host})와 같아야 한다. 브라우저는 다른 사이트에서
          보낸 POST에 늘 Origin을 붙인다. 없으면(브라우저가 아닌 도구) Host 검사만 믿는다.
        - Content-Type이 application/json이어야 한다. 다른 사이트가 JSON으로 보내려면 브라우저가
          먼저 OPTIONS로 물어보는데, 이 서버는 OPTIONS에 답하지 않아 본 요청이 나가지 않는다.
        """
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{self.headers.get('Host') or ''}":
            return False
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        return ctype == "application/json"

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json")

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "이 PC에서만 열 수 있어요"})
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        routes = {
            "/api/devices": self.app.devices,
            "/api/status": self.app.status,
            "/api/presets": lambda: {"labels": QUICK_LABELS},
        }
        if path not in routes:
            return self._json(404, {"ok": False, "error": "없는 주소"})
        self._call(routes[path])

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self.close_connection = True
            return self._json(413, {"ok": False, "error": "요청이 너무 커요"})
        raw = self.rfile.read(n)  # 먼저 다 읽어야 거절해도 연결이 깨지지 않는다
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "이 PC에서만 열 수 있어요"})
        if not self._same_origin_json():
            return self._json(403, {"ok": False, "error": "이 화면에서 보낸 요청만 받아요"})
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"ok": False, "error": "JSON이 아니에요"})
        app = self.app
        routes = {
            "/api/select": lambda: app.select(str(body.get("serial", ""))),
            "/api/start": lambda: app.start(str(body.get("kind", ""))),
            "/api/mark": lambda: app.mark(str(body.get("text", ""))),
            "/api/stop": app.stop,
            "/api/review": lambda: app.review(body.get("file") or None),
            "/api/save": lambda: app.save(str(body.get("file", "")), body.get("items") or []),
            "/api/whitelist": app.whitelist,
        }
        path = self.path.split("?", 1)[0]
        if path not in routes:
            return self._json(404, {"ok": False, "error": "없는 주소"})
        self._call(routes[path])

    def _call(self, fn):
        try:
            with self.app.lock:
                out = fn()
        except AdbError as e:
            return self._json(400, {"ok": False, "error": str(e), "fix": e.fix})
        except (ValueError, KeyError) as e:
            return self._json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # 화면에 보여 주고 서버는 계속 돈다
            return self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        self._json(200, {"ok": True, **out})


def make_server(app: CollectApp, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((HOST, port), Handler)
    srv.daemon_threads = True
    srv.app = app  # type: ignore[attr-defined]
    return srv
