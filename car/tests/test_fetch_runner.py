"""fetch_runner 테스트: 가져오기 도구를 하나만 켜고, Ctrl+C로 끄고, 끝을 알린다."""

import signal
import subprocess
import threading
from pathlib import Path

import pytest

from car import fetch_runner
from car.fetch_runner import (
    EXIT_DONE,
    EXIT_FALL,
    FETCH_OPTIONS,
    FetchRunner,
    fetch_command,
    finish_message,
    start_message,
    unknown_target_message,
)

SCRIPT = Path("/home/ubuntu/shared/watchout/fetch_run.py")


class FakeProc:
    """끝 번호를 정해 주면 끝나는 가짜 프로그램."""

    def __init__(self) -> None:
        self.signals: list[int] = []
        self.killed = False
        self._done = threading.Event()
        self._code = 0

    def finish(self, code: int) -> None:
        self._code = code
        self._done.set()

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)

    def kill(self) -> None:
        self.killed = True
        self.finish(-9)

    def wait(self, timeout: float | None = None) -> int:
        if not self._done.wait(timeout):
            raise subprocess.TimeoutExpired("fetch_run", timeout)
        return self._code


class Harness:
    def __init__(self, tmp_path: Path, script: Path | None = SCRIPT) -> None:
        self.procs: list[FakeProc] = []
        self.calls: list[tuple[list[str], dict]] = []
        self.finished: list[tuple[str, int, bool]] = []
        self.done = threading.Event()
        self.runner = FetchRunner(
            script, self._on_finish, popen=self._popen, log_file=tmp_path / "fetch.log"
        )

    def _popen(self, args, **kwargs):
        proc = FakeProc()
        self.procs.append(proc)
        self.calls.append((args, kwargs))
        return proc

    def _on_finish(self, target: str, code: int, cancelled: bool) -> None:
        self.finished.append((target, code, cancelled))
        self.done.set()


def test_command_runs_practiced_fetch_with_real_grab():
    args = fetch_command(SCRIPT, "remote")
    assert args[1:3] == [str(SCRIPT), "remote"]
    assert tuple(args[3:]) == FETCH_OPTIONS
    assert "--grab" in args and args[args.index("--grab") + 1] == "arm"
    assert args[args.index("--release") + 1] == "arm"
    assert "--all-around" in args  # 주인을 바라보고 시작하니 물건은 옆·뒤에도 있다 (360°)


def test_start_runs_one_tool_in_its_folder(tmp_path):
    h = Harness(tmp_path)
    assert h.runner.start("cup")
    assert h.runner.running
    assert h.calls[0][1]["cwd"] == str(SCRIPT.parent)  # 도구 옆 파일(obj_wrist 등)을 읽는다
    assert not h.runner.start("phone")  # 이미 가져오는 중
    assert len(h.procs) == 1
    h.procs[0].finish(EXIT_DONE)
    assert h.done.wait(2)
    assert h.finished == [("cup", EXIT_DONE, False)]
    assert not h.runner.running
    assert h.runner.start("phone")  # 끝나면 다시 켤 수 있다


def test_cancel_sends_ctrl_c_once_and_reports_cancelled(tmp_path):
    h = Harness(tmp_path)
    h.runner.start("remote")
    assert h.runner.cancel()
    assert not h.runner.cancel()  # 두 번 보내지 않는다
    assert h.procs[0].signals == [signal.SIGINT]
    h.procs[0].finish(1)
    assert h.done.wait(2)
    assert h.finished == [("remote", 1, True)]


def test_cancel_kills_when_tool_ignores_ctrl_c(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_runner, "STOP_WAIT_S", 0.05)
    h = Harness(tmp_path)
    h.runner.start("remote")
    h.runner.cancel()
    assert h.done.wait(2)
    assert h.procs[0].killed
    assert h.finished[0][2] is True


def test_nothing_to_cancel_and_no_script(tmp_path):
    h = Harness(tmp_path)
    assert not h.runner.cancel()
    none = Harness(tmp_path, script=None)
    assert not none.runner.available
    assert not none.runner.start("remote")
    assert none.procs == []


def test_glasses_is_a_fetch_target():
    assert "glasses" in fetch_runner.FETCH_TARGETS  # 성완님 모델은 안경을 안다


@pytest.mark.parametrize(
    ("cmd", "target", "keep"),
    [
        ("grab", "remote", True),
        ("approach", None, True),
        ("approach", "user", True),
        ("follow", "user", True),
        ("approach", "object", False),
        ("stop", None, False),
        ("move", None, False),
        ("go_home", None, False),
    ],
)
def test_keeps_fetch(cmd, target, keep):
    assert fetch_runner.keeps_fetch(cmd, target) is keep


def test_fetch_game_runs_practiced_teddy_fetch():
    cmd = fetch_runner.fetch_command(Path("fetch_run.py"), fetch_runner.GAME_TARGET)

    assert cmd[2] == "teddy"
    assert "--turn-away" in cmd and "180" in cmd  # 주인을 등지고 돈다
    assert "--all-around" not in cmd  # 앞쪽만 본다
    assert cmd[cmd.index("--grab") + 1] == "arm"  # 성완님이 인형도 잡는다 (2026-12-16)
    assert cmd[cmd.index("--release") + 1] == "arm"


def test_is_fetch_game():
    assert fetch_runner.is_fetch_game({"target": "remote", "game": "fetch"})
    assert not fetch_runner.is_fetch_game({"target": "remote"})
    assert not fetch_runner.is_fetch_game({"target": "remote", "game": None})


def test_fetch_game_messages():
    teddy = fetch_runner.GAME_TARGET
    assert "물어와" in fetch_runner.start_message(teddy)
    assert fetch_runner.finish_message(teddy, 0) == "🐶 인형 물어왔어요"
    assert "끝내지 못" in fetch_runner.finish_message(teddy, 2)
    assert fetch_runner.finish_message(teddy, 4) is None


def test_messages():
    assert "리모컨" in start_message("remote")
    assert "약" in unknown_target_message("medicine")
    assert "가져왔어요" in finish_message("cup", EXIT_DONE)
    assert "못" in finish_message("cup", 2)
    assert finish_message("cup", EXIT_FALL) is None  # 낙상 확인이 알린다


@pytest.mark.parametrize("target", ["medicine"])
def test_unknown_targets_are_not_fetch_targets(target):
    assert target not in fetch_runner.FETCH_TARGETS
