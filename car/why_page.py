"""'왜 안 됐나' 페이지: 차 기록을 읽어 마지막 명령이 왜 안 됐는지 쉬운 말로 보여 준다.

시험하다 잘 안 되면 폰 브라우저로 http://<차 주소>:8082 를 연다 (같은 와이파이에서만).
차가 이미 남기는 글자 기록만 읽는다:
- 차 노드 /tmp/car_node.log (폰 연결, 멈춤, 이리 와 결과, 가져오기 시작·끝)
- 가져오기 도구 /tmp/fetch_run.log (물어와 단계별 성공·실패·시간)
사진·영상·비밀번호는 읽지도 보여 주지도 않는다. 차·팔에 명령을 보내지 않는다.

이 모듈의 글자 해석(파싱) 함수는 파일·네트워크에 접근하지 않아 PC에서 시험한다.
차에서 켜기: python3 -m car.why_page (차 자동 실행 autostart_why_page.sh)
"""

from __future__ import annotations

import html
import os
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8082
CAR_LOG = Path("/tmp/car_node.log")
CAR_PREV_LOG = Path("/tmp/car_node.prev.log")  # 차 노드를 다시 켜기 전 기록
FETCH_LOG = Path("/tmp/fetch_run.log")
REFRESH_S = 5
MAX_EVENTS = 15
READ_TAIL_BYTES = 200_000  # 기록이 길어도 끝부분만 읽는다
KST = timezone(timedelta(hours=9))  # 컨테이너 시계는 UTC

# 가져오기 도구 단계 이름 → 화면 이름
STEP_NAMES = {
    "search": "인형 찾기",
    "approach_object": "인형 앞까지 가기",
    "grab": "잡기",
    "go_to_owner": "주인 앞으로 돌아오기",
    "release": "건네기",
}

# 실패 이유 → 쉬운 말. 기록에 나오는 영어 이유를 그대로 찾는다
REASONS = {
    "not_seen": (
        "팔 손목 카메라로 물건을 못 봤어요. 차가 물건 앞에 비뚤게 서거나 조금 멀리 섰을 수 있어요"
    ),
    "turned": "물건이 너무 돌아가 있어서 팔이 안 잡았어요",
    "too_far": "물건이 팔이 닿는 자리에서 너무 벗어나 있었어요",
    "out_of_reach": "물건이 팔이 닿지 않는 곳에 있었어요",
    "busy": "팔이 아직 앞 동작을 하는 중이었어요",
    "stop_unconfirmed": "팔이 멈췄는지 확인하지 못했어요. 팔을 한 번 멈춰 주세요",
    "timeout": "팔 동작이 너무 오래 걸려 그만뒀어요",
    "not_found": "물건(인형)을 못 찾았어요. 차 앞쪽 2m 안 바닥에 있는지 봐 주세요",
    "cannot_reach": "물건 앞까지 못 갔어요",
    "not_taken": "건네기에서 아무도 안 받아서 들고 있어요",
    "owner_lost": "주인한테 가다가 주인을 놓쳤어요",
    "no_beacon": "워치 빛을 못 찾았어요. 워치 화면이 깜빡이는지 봐 주세요",
}
OBSTACLE_TEXT = "물건 앞에 다른 장애물이 있어 멈췄어요"

_TIMED = re.compile(r"^\s*(\d+(?:\.\d+)?)s (.*)$")
_STEP = re.compile(r"^--- (\w+): (성공|실패)\s*(\w*) \((\d+)초\)")
_RESULT_MSG = re.compile(r"msg='([^']*)'")
_RESULT_REASON = re.compile(r"reason='([^']*)'")
_REPLY_REASON = re.compile(r"'reason': '(\w+)'")
_CAR_LINE = re.compile(r"\[(\d{9,}\.\d+)\] \[watchout_car\]: (.*?)(?:\x1b\[0m)?$")


@dataclass(frozen=True)
class Step:
    name: str
    ok: bool
    seconds: int
    why: str = ""


@dataclass
class FetchRun:
    """가져오기 도구 한 번 실행."""

    steps: list[Step] = field(default_factory=list)
    finished: bool = False
    total_s: int | None = None
    result_msg: str = ""
    result_reason: str = ""
    why: str = ""

    @property
    def ok(self) -> bool:
        return self.finished and bool(self.steps) and all(s.ok for s in self.steps)


@dataclass(frozen=True)
class Event:
    ts: float
    text: str
    bad: bool = False


def split_runs(lines: Iterable[str]) -> list[list[str]]:
    """가져오기 기록(여러 번 실행이 이어 붙음)을 실행마다 나눈다. 시간이 거꾸로 가면 새 실행."""
    runs: list[list[str]] = []
    last_t: float | None = None
    for line in lines:
        m = _TIMED.match(line)
        if m is None:
            if line.startswith("Traceback"):
                runs.append([line])
                last_t = None
            elif runs:
                runs[-1].append(line)
            continue
        t = float(m.group(1))
        if last_t is None or t + 1.0 < last_t:
            runs.append([])
        runs[-1].append(line)
        last_t = t
    return runs


def parse_run(lines: Sequence[str]) -> FetchRun:
    """한 번 실행의 기록 → 단계별 결과와 쉬운 말 이유."""
    run = FetchRun()
    last_reply_reason = ""
    obstacle = False
    for raw in lines:
        if raw.startswith("Traceback") or raw.startswith("ImportError"):
            run.why = "가져오기 도구가 시작하다 오류로 꺼졌어요 (차 담당이 봐야 해요)"
            continue
        m = _TIMED.match(raw)
        if m is None:
            continue
        t, text = float(m.group(1)), m.group(2).strip()
        if text.startswith("차 노드 이리 와 답:"):
            arrived = "'arrived'" in text
            run.steps.append(
                Step(
                    "이리 와 (빛 찾아 주인 앞)",
                    arrived,
                    round(t),
                    "" if arrived else "주인 앞에 못 갔어요",
                )
            )
            continue
        if OBSTACLE_TEXT in text:
            obstacle = True
        r = _REPLY_REASON.search(text)
        if r is not None:
            last_reply_reason = r.group(1)
        if text.endswith("답: None"):
            last_reply_reason = "no_reply"
        s = _STEP.match(text)
        if s is not None:
            key, ok, code, sec = s.group(1), s.group(2) == "성공", s.group(3), int(s.group(4))
            why = "" if ok else _step_why(key, code, last_reply_reason, obstacle)
            run.steps.append(Step(STEP_NAMES.get(key, key), ok, sec, why))
            last_reply_reason, obstacle = "", False
            continue
        if text.startswith("결과:"):
            msg = _RESULT_MSG.search(text)
            reason = _RESULT_REASON.search(text)
            run.result_msg = msg.group(1).replace("리모컨", "물건") if msg else ""
            run.result_reason = reason.group(1) if reason else ""
        elif text.startswith("총 "):
            digits = re.findall(r"\d+", text)
            run.total_s = int(digits[0]) if digits else None
        elif text == "끝":
            run.finished = True
    if not run.why:
        failed = [s for s in run.steps if not s.ok]
        if failed:
            run.why = failed[-1].why
        elif run.result_reason:
            run.why = REASONS.get(run.result_reason, run.result_msg)
    return run


def _step_why(key: str, code: str, reply_reason: str, obstacle: bool) -> str:
    if obstacle:
        return (
            "인형 쪽으로 가다 앞 40cm 안에 무언가가 보여 멈췄어요"
            " (아무것도 없었다면 차가 잘못 본 것)"
        )
    if reply_reason == "no_reply":
        return "팔이 정해진 시간 안에 답하지 않았어요"
    if reply_reason in REASONS:
        return REASONS[reply_reason]
    if code in REASONS:
        return REASONS[code]
    return f"{STEP_NAMES.get(key, key)}에 실패했어요 ({code or '이유 없음'})"


def car_events(lines: Iterable[str]) -> list[Event]:
    """차 노드 기록 → 사람이 알아볼 중요한 일들 (시간 순)."""
    events: list[Event] = []
    for line in lines:
        m = _CAR_LINE.search(line.rstrip())
        if m is None:
            continue
        ts, text = float(m.group(1)), m.group(2)
        event = _car_event(ts, text)
        if event is not None:
            events.append(event)
    return events


def _car_event(ts: float, text: str) -> Event | None:
    if text.startswith("link lost"):
        return Event(ts, "📵 폰 연결이 끊겼어요 (하던 동작을 멈춰요)", True)
    if text.startswith("link back"):
        return Event(ts, "📶 폰이 다시 연결됐어요")
    if text.startswith("fetch cancelled by"):
        who = text.removeprefix("fetch cancelled by").strip()
        return Event(ts, f"⛔ 물어와가 취소됐어요: {_who(who)}", True)
    if text.startswith("STOP"):
        return Event(ts, f"✋ 멈춤 명령 ({_who(text.removeprefix('STOP').strip())})")
    if "fetch" in text and text.endswith("started"):
        return Event(ts, "🐶 물어와 시작")
    if text.startswith("fetch") and "finished" in text:
        ok = "exit 0" in text
        return Event(
            ts,
            "🐶 물어와 성공" if ok else f"🐶 물어와 끝 ({text.split(':', 1)[-1].strip()})",
            not ok,
        )
    if text.startswith("owner call finished"):
        if "found=True" in text:
            return Event(ts, "💡 워치 빛을 찾아 주인 앞에 왔어요")
        reason = _RESULT_REASON.search(text)
        why = REASONS.get(reason.group(1), reason.group(1)) if reason else "취소됨"
        return Event(ts, f"💡 이리 와 실패: {why}", True)
    if text.startswith("approach object finished"):
        if text.split(":", 1)[1].strip().startswith("arrived"):
            return Event(ts, "📦 물건 앞에 도착")
        return Event(
            ts, f"📦 물건 앞에 못 감 ({text.split(':', 1)[1].split(',')[0].strip()})", True
        )
    if text.startswith("owner approach: blocked"):
        return Event(ts, "🚧 앞이 막혀 주인한테 못 갔어요", True)
    if text.startswith("fall suspected"):
        return Event(ts, "🆘 낙상 신호를 받았어요")
    if text.startswith("MQTT connected"):
        return Event(ts, "🔌 차 프로그램이 켜졌어요")
    return None


def _who(source: str) -> str:
    names = {
        "(button)": "폰 버튼",
        "(gesture)": "워치 제스처",
        "(voice)": "음성",
        "(chat)": "채팅",
        "(guardian)": "보호자",
        "link": "폰 연결 끊김",
    }
    for key, name in names.items():
        if key in source:
            return name
    return source or "알 수 없음"


def phone_linked(events: Sequence[Event]) -> bool | None:
    """마지막 연결 기록으로 본 폰 연결. 기록이 없으면 None."""
    for e in reversed(events):
        if e.text.startswith("📵"):
            return False
        if e.text.startswith("📶"):
            return True
    return None


# ---------- 화면 ----------


def render(
    run: FetchRun | None,
    run_end: float | None,
    events: Sequence[Event],
    running: dict[str, bool],
    now: float,
) -> str:
    """페이지 HTML. 기록에서 나온 글자는 모두 escape 한다."""
    e = html.escape
    parts = [
        "<!doctype html><html lang='ko'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<meta http-equiv='refresh' content='{REFRESH_S}'><title>왜 안 됐나</title><style>",
        "body{font-family:sans-serif;background:#111;color:#eee;margin:0;padding:16px}",
        ".card{background:#1d1d1d;border-radius:14px;padding:14px;margin-bottom:12px}",
        ".big{font-size:1.25em;font-weight:bold;line-height:1.4}.ok{color:#6c6}.bad{color:#f77}",
        ".dim{color:#999;font-size:.85em}li{margin:6px 0}ul{padding-left:18px;margin:6px 0}",
        "</style></head><body>",
    ]
    linked = phone_linked(events)
    link_text = {True: "<span class='ok'>연결됨</span>", False: "<span class='bad'>끊김</span>"}
    on_text = {True: "<span class='ok'>켜짐</span>", False: "<span class='bad'>꺼짐</span>"}
    status = [
        f"폰: {link_text.get(linked, '모름')}",
        *(f"{e(name)}: {on_text[on]}" for name, on in running.items()),
    ]
    parts.append(f"<div class='card dim'>{' · '.join(status)} · {_clock(now)} 기준</div>")
    parts.append("<div class='card'>")
    if run is None:
        parts.append("<div class='big'>아직 물어와 기록이 없어요</div>")
    else:
        when = (
            f"{_clock(run_end)} 끝남"
            if run_end is not None and run.finished
            else "진행 중이거나 끊김"
        )
        if run.ok:
            head = "<span class='ok'>✅ 마지막 물어와 성공</span>"
        elif not run.finished:
            head = "⏳ 물어와 하는 중 (또는 중간에 꺼짐)"
        else:
            why = run.why or run.result_msg or "이유를 못 찾았어요"
            head = f"<span class='bad'>❌ 물어와 실패</span>: {e(why)}"
        total = f" · 총 {run.total_s}초" if run.total_s is not None else ""
        parts.append(f"<div class='big'>{head}</div><div class='dim'>{e(when)}{total}</div><ul>")
        for s in run.steps:
            mark = "✅" if s.ok else "❌"
            why = f"<br><span class='bad'>{e(s.why)}</span>" if s.why else ""
            parts.append(f"<li>{mark} {e(s.name)} <span class='dim'>{s.seconds}초</span>{why}</li>")
        parts.append("</ul>")
    parts.append("</div><div class='card'><b>최근 일</b><ul>")
    for ev in reversed(events[-MAX_EVENTS:]):
        cls = " class='bad'" if ev.bad else ""
        parts.append(f"<li{cls}><span class='dim'>{_clock(ev.ts)}</span> {e(ev.text)}</li>")
    if not events:
        parts.append("<li class='dim'>기록 없음</li>")
    parts.append("</ul></div></body></html>")
    return "".join(parts)


def _clock(ts: float | None) -> str:
    if ts is None:
        return "-"
    return datetime.fromtimestamp(ts, KST).strftime("%H:%M:%S")


# ---------- 차에서 (파일·프로세스 읽기) ----------


def _tail_lines(path: Path) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - READ_TAIL_BYTES))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > READ_TAIL_BYTES else lines  # 잘린 첫 줄은 버린다


def _running(*needles: str) -> dict[str, bool]:
    found = dict.fromkeys(needles, False)
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = (
                Path(f"/proc/{pid}/cmdline")
                .read_bytes()
                .replace(b"\0", b" ")
                .decode(errors="replace")
            )
        except OSError:
            continue
        for needle in needles:
            if needle in cmd:
                found[needle] = True
    return found


def build_page(now: float | None = None) -> str:
    now = time.time() if now is None else now
    runs = split_runs(_tail_lines(FETCH_LOG))
    run = parse_run(runs[-1]) if runs else None
    try:
        run_end = FETCH_LOG.stat().st_mtime
    except OSError:
        run_end = None
    events = car_events(_tail_lines(CAR_PREV_LOG) + _tail_lines(CAR_LOG))
    procs = _running("car.watchout_car_node", "30_arm_service.py")
    running = {
        "차 프로그램": procs["car.watchout_car_node"],
        "팔 프로그램": procs["30_arm_service.py"],
    }
    return render(run, run_end, events, running, now)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (http.server 이름)
        if self.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        try:
            body = build_page().encode("utf-8")
            code = 200
        except Exception as exc:  # 페이지가 죽지 않게: 화면에는 짧게, 원인은 차 기록에
            self.log_error("page failed: %r", exc)
            body = "기록을 읽다 오류가 났어요".encode()
            code = 500
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass  # 5초마다 오는 새로 고침은 남기지 않는다


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), _Handler)
    print(f"why page on port {PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
