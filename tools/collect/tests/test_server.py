"""웹 화면 주소 테스트 (#236). 가짜 adb(가짜 워치)로 서버를 이 PC에 잠깐 띄운다."""

import json
import re
import shlex
import threading
import urllib.error
import urllib.request

import pytest

from tools.collect import adb as A
from tools.collect.server import CollectApp, make_server
from tools.collect.tests.fake import Rec

WATCH = "192.168.0.7:41235"
DEVICES = (
    "List of devices attached\n"
    "R3CW10ABCDE device product:x model:SM_S921N device:e1q transport_id:1\n"
    f"{WATCH} device product:y model:SM_R935N device:fresh7 transport_id:3\n"
)


class FakeWatch:
    """am broadcast·ls·pull에 워치처럼 답한다. 꺼낸 기록은 가짜 낙상 1번 + 받은 이름표"""

    def __init__(self, devices=DEVICES):
        self.devices = devices
        self.blocked = False  # 안드로이드 12+ 백그라운드 서비스 막힘 흉내
        self.whitelisted = False
        self.recording = False
        self.kind = ""
        self.marks: list[str] = []
        self.file = ""
        self.last_file = ""

    def _reply(self, obj, code=0):
        return (
            0,
            f'Broadcast completed: result={code}, data="{json.dumps(obj, ensure_ascii=False)}"\n',
            "",
        )

    def _status(self):
        if self.recording:
            return {
                "recording": True,
                "kind": self.kind,
                "file": self.file,
                "started_ms": 1,
                "marks": len(self.marks),
            }
        return {"recording": False, "last_file": self.last_file}

    def __call__(self, argv, timeout):
        args = argv[1:]
        if args == ["devices", "-l"]:
            return 0, self.devices, ""
        assert args[:2] == ["-s", WATCH], args
        if args[2] == "pull":
            r = Rec(100)
            r.fall(60)
            for k, text in enumerate(self.marks):
                r.mark(70 + k * 5, text)
            r.write(args[4], self.kind)
            return 0, "1 file pulled\n", ""
        cmd = args[3]
        if cmd == A.WHITELIST_CMD:
            self.whitelisted, self.blocked = True, False
            return 0, "Added: com.watchout.mobile.tools", ""
        if cmd.startswith("ls "):
            return 0, f"{self.last_file}\nsession__old.csv\n", ""
        words = shlex.split(cmd)
        assert words[:3] == ["am", "broadcast", "--include-stopped-packages"]
        action = words[words.index("-a") + 1]
        extras = {}
        for i, w in enumerate(words):
            if w == "--es":
                extras[words[i + 1]] = words[i + 2]
        if action == A.ACTION_START:
            if self.recording:  # 워치는 새로 시작하지 않고 지금 상태를 돌려준다
                return self._reply(self._status())
            if self.blocked:
                return self._reply({"error": "백그라운드라 기록 서비스를 못 켰어요"}, 1)
            self.recording, self.kind, self.marks = True, extras["kind"], []
            self.file = f"collect__{self.kind}__20261210-141530.csv"
        elif action == A.ACTION_MARK:
            self.marks.append(extras["text"])
        elif action == A.ACTION_STOP:
            self.recording, self.last_file = False, self.file
            return self._reply({"recording": False, "file": self.file, "marks": len(self.marks)})
        return self._reply(self._status())


@pytest.fixture
def served(tmp_path):
    fake = FakeWatch()
    app = CollectApp(A.Adb("adb", fake), tmp_path / "collect")
    srv = make_server(app, 0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base, fake, app
    srv.shutdown()
    srv.server_close()


def call(base, path, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, headers=headers or {})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def test_page_and_presets(served):
    base, _, _ = served
    with urllib.request.urlopen(base + "/", timeout=10) as r:
        html = r.read().decode()
    assert "WatchOut 데이터 모으기" in html and "http" not in re.sub(
        r"http://www\.w3\.org", "", html
    )
    code, j = call(base, "/api/presets")
    assert (
        code == 200
        and "앞으로 넘어짐" in j["labels"]["fall"]
        and "부르기" in j["labels"]["gesture"]
    )


def test_full_flow_start_mark_stop_review_save(served, tmp_path):
    base, fake, _ = served
    code, j = call(base, "/api/devices")
    assert code == 200 and j["selected"] == WATCH and len(j["devices"]) == 2

    code, j = call(base, "/api/start", {"kind": "fall"})
    assert code == 200 and j["watch"]["recording"] is True
    code, j = call(base, "/api/start", {"kind": "fall"})  # 같은 종류: 그대로 이어 감
    assert code == 200 and j["watch"]["recording"] is True
    code, j = call(base, "/api/start", {"kind": "daily"})
    assert code == 400 and "이미 fall 기록 중" in j["error"]

    code, j = call(base, "/api/mark", {"text": "앞으로 넘어짐, 쿵"})
    assert code == 200 and j["sent"][-1]["text"] == "앞으로 넘어짐, 쿵"
    assert fake.marks == ["앞으로 넘어짐 쿵"]  # 쉼표는 띄어쓰기로

    code, j = call(base, "/api/status")
    assert j["watch"]["recording"] is True and j["watch"]["marks"] == 1 and len(j["sent"]) == 1

    code, j = call(base, "/api/stop", {})
    assert code == 200 and j["watch"]["recording"] is False
    rev = j["review"]
    assert rev["file"] == "collect__fall__20261210-141530.csv" and rev["kind"] == "fall"
    [m] = rev["marks"]
    best = m["candidates"][m["chosen"]]
    assert abs((best["event_ms"] - 1_796_000_000_000) / 1000 - 60) < 0.1
    assert m["plot"]["g"] and m["plot"]["w"]

    items = [
        {
            "mark_text": m["label"],
            "mark_ms": m["mark_ms"],
            "label": "앞으로 넘어짐",
            "kind": "fall",
            "event_ms": best["event_ms"],
            "start_ms": best["start_ms"],
            "end_ms": best["end_ms"],
            "peak_ms": best["peak_ms"],
            "accepted": True,
        }
    ]
    code, j = call(base, "/api/save", {"file": rev["file"], "items": items})
    assert code == 200 and j["accepted"] == 1
    day = list((tmp_path / "collect").glob("2*/labels.csv"))
    assert len(day) == 1 and "앞으로 넘어짐" in day[0].read_text(encoding="utf-8")

    # 다시 꺼내기(파일 이름 없이) → 워치의 마지막 기록
    code, j = call(base, "/api/review", {})
    assert code == 200 and j["file"] == rev["file"]


def test_errors_are_shown(served):
    base, fake, app = served
    code, j = call(base, "/api/save", {"file": "x.csv", "items": []})
    assert code == 400 and "먼저" in j["error"]
    code, j = call(base, "/api/nothing")
    assert code == 404
    code, j = call(base, "/api/start", {"kind": "fall"}, headers={"Host": "evil.example"})
    assert code == 403
    fake.devices = "List of devices attached\nR3CW10ABCDE device model:SM_S921N\n"
    app.serial = None
    code, j = call(base, "/api/status")
    assert code == 400 and "워치를 찾지 못했어요" in j["error"]


def post_raw(base, path, data, headers):
    req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def test_post_only_from_this_page_as_json(served):
    # 다른 웹 페이지가 127.0.0.1로 보내는 요청(CSRF)은 Host가 맞아도 막는다
    base, fake, _ = served
    body = json.dumps({"kind": "fall"}).encode()
    json_type = {"Content-Type": "application/json"}

    code, _ = post_raw(base, "/api/start", body, {**json_type, "Origin": "http://evil.example"})
    assert code == 403
    code, _ = post_raw(base, "/api/whitelist", b"{}", {**json_type, "Origin": "null"})
    assert code == 403
    # 폼·text/plain(브라우저가 미리 묻지 않고 보내는 모양)은 막는다
    code, _ = post_raw(base, "/api/start", body, {"Content-Type": "text/plain"})
    assert code == 403
    code, _ = post_raw(base, "/api/stop", b"", {})
    assert code == 403
    assert fake.recording is False and fake.whitelisted is False

    # 이 화면(같은 주소)에서 보낸 JSON은 받는다
    same = {"Content-Type": "application/json; charset=utf-8", "Origin": base}
    code, j = post_raw(base, "/api/start", body, same)
    assert code == 200 and j["watch"]["recording"] is True


def test_watch_started_demo_is_reflected(served):
    base, fake, _ = served
    fake.recording, fake.kind, fake.file = True, "fall", "collect__fall__20261210-150000.csv"
    fake.marks = ["fall_demo"]  # 워치 화면에서 시작한 낙상 시연
    code, j = call(base, "/api/status")
    assert j["watch"]["kind"] == "fall" and j["watch"]["marks"] == 1
    code, j = call(base, "/api/mark", {"text": "옆으로 넘어짐"})
    assert code == 200
    code, j = call(base, "/api/stop", {})
    assert code == 200 and [m["label"] for m in j["review"]["marks"]] == ["옆으로 넘어짐"]


def test_background_block_shows_hint_and_whitelist_only_on_request(served):
    base, fake, _ = served
    fake.blocked = True
    code, j = call(base, "/api/start", {"kind": "daily"})
    assert code == 400 and j["fix"] == "whitelist"
    assert "dumpsys deviceidle whitelist +com.watchout.mobile.tools" in j["error"]
    assert fake.whitelisted is False  # 저절로 설정을 바꾸지 않는다
    code, j = call(base, "/api/whitelist", {})
    assert code == 200 and fake.whitelisted
    code, j = call(base, "/api/start", {"kind": "daily"})
    assert code == 200 and j["watch"]["kind"] == "daily"
