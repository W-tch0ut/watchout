"""폰·워치 "가져와"(grab) 명령 → 차의 가져오기 도구를 켜고 끈다 (2026-12-15 사용자 결정).

가져오기 순서(이리 와 → 찾기 → 물건 앞 → 성완님 잡기 → 주인 앞 자리로 돌아오기 → 건네기)는
차에만 있는 시험 도구 `fetch_run.py`(리포 밖, 차 `~/shared/watchout/`)가 한다. 차 노드는 그 도구를
자식 프로그램으로 켜고, 사람이 다른 명령·멈춤을 주거나 연결이 끊기면 Ctrl+C(SIGINT)로 끈다.
도구는 Ctrl+C를 받으면 차와 팔에 멈춤을 보내고 끝난다. 낙상 신호를 받으면 도구가 스스로 끝나고
(끝 번호 4) 차 노드가 든 물건을 내려놓는다 (car/fall_putdown.py).

도구가 차 노드에 보내는 명령은 source "fetch"로 온다. 차 노드는 그것을 사람이 새로 시킨 명령으로
보지 않는다 (가져오기를 끊지 않고, 폰이 붙어 있다는 표시로도 쓰지 않는다).

프로그램을 켜는 함수(popen)를 받아서 차 없이 테스트한다.
"""

from __future__ import annotations

import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

FETCH_SOURCE = "fetch"
# 도구가 찾기·다시 보기에 쓰는 성완님 손목 학습 모델(my_best)이 아는 물건만. 약은 아직 못 찾는다
FETCH_TARGETS = ("remote", "phone", "cup", "glasses")
TARGET_NAMES = {
    "remote": "리모컨",
    "phone": "폰",
    "cup": "컵",
    "medicine": "약",
    "glasses": "안경",
    "teddy": "인형",
}
# 🐶 물어와 (#286 앱): grab remote에 "game":"fetch" 꼬리표. 차는 연습한 인형 물어와를 한다
GAME_FIELD = "game"
GAME_FETCH = "fetch"
GAME_TARGET = "teddy"
# 연습한 인형 물어와 (2026-12-11 실물 한 바퀴): 이리 와 → 주인을 등지고 180° 돌기 → 던질 시간 5초
# → 앞쪽만 보며 인형 찾기 → 인형 앞 → 성완님 잡기 → 이리 와로 섰던 자리로 돌아오기 → 건네기.
# 처음엔 팔이 인형을 못 잡아 잡기·건네기를 건너뛰었다 (2026-12-16 사용자 결정으로 넣음).
# 연습 때는 --wait-signal로 이리 와 뒤 버튼을 기다렸지만, 이제 그 버튼이 처음부터 도구를 켠다
GAME_OPTIONS = (
    "--call-node",
    "--return-to-spot",
    "--turn-away",
    "180",
    "--throw-wait",
    "5",
    "--grab",
    "arm",
    "--release",
    "arm",
)
# 연습한 가져오기 (#136 단계 + 실제 잡기·건네기). 주인 앞이 아니면 이리 와부터 한다.
# 찾기는 차를 돌려 360° (--all-around): 가져와는 주인을 바라보고 서서 시작하니 물건이 옆·뒤에 있다
# (앞쪽만 보는 FETCH_SEARCH는 주인을 등지고 서는 물어와용, 2026-12-15 사용자 결정)
# 찾기 전에 물어와처럼 180° 돌아 주인을 등지고 뒤부터 본다 (2026-12-17 사용자 결정).
# 돌아오는 자리는 돌기 전에 기억하므로 주인 앞으로 돌아온다
FETCH_OPTIONS = (
    "--call-node",
    "--return-to-spot",
    "--turn-away",
    "180",
    "--all-around",
    "--grab",
    "arm",
    "--release",
    "arm",
)
LOG_FILE = Path(tempfile.gettempdir()) / "fetch_run.log"  # 차에서는 /tmp
# Ctrl+C 뒤 이만큼 기다려도 안 끝나면 강제로 끈다 (차·팔 멈춤은 차 노드가 이미 보냄)
STOP_WAIT_S = 5.0
EXIT_DONE = 0
EXIT_FALL = 4  # fetch_run.FALL_EXIT_CODE: 낙상 신호로 그만둠


BUSY_MESSAGE = "이미 가져오는 중이에요"


def keeps_fetch(cmd: str, target: object = None) -> bool:
    """가져오는 동안 와도 가져오기를 그만두지 않는 명령인가.

    가져와(grab)와 "이리 와"(approach, 사람에게): 가져오기도 먼저 주인을 찾아가고, 워치로
    "이리 와"를 하면 빛이 켜져 오히려 돕는다. 2026-12-15 실물: 워치로 가져와를 보낸 뒤 이리 와
    제스처가 와서 가져오기가 꺼지고 차가 쉬었다. 멈춤·다른 움직임은 그만둔다.
    """
    if cmd == "grab":
        return True
    return cmd in ("approach", "follow") and (target is None or target == "user")


def is_fetch_game(args: dict) -> bool:
    """🐶 물어와 버튼이 보낸 grab인가 ("game":"fetch")."""
    return args.get(GAME_FIELD) == GAME_FETCH


def target_name(target: str) -> str:
    return TARGET_NAMES.get(target, target)


def start_message(target: str) -> str:
    if target == GAME_TARGET:
        return "🐶 물어와! 차가 돌아서면 인형을 던져 주세요"
    return f"📦 {target_name(target)} 가져오러 가요"


def unknown_target_message(target: str) -> str:
    return f"아직 못 찾는 물건이에요 ({target_name(target)})"


def finish_message(target: str, code: int) -> str | None:
    """도구가 스스로 끝났을 때 폰에 남길 말. 낙상으로 그만두면 None (낙상 확인이 알린다)."""
    if code == EXIT_FALL:
        return None
    if target == GAME_TARGET:
        return "🐶 인형 물어왔어요" if code == EXIT_DONE else "물어와를 끝내지 못했어요"
    if code == EXIT_DONE:
        return f"📦 {target_name(target)} 가져왔어요"
    return f"{target_name(target)} 가져오기를 끝내지 못했어요"


def fetch_command(script: Path, target: str) -> list[str]:
    options = GAME_OPTIONS if target == GAME_TARGET else FETCH_OPTIONS
    return [sys.executable, str(script), target, *options]


class FetchRunner:
    """가져오기 도구 하나만 켠다. 끝나면 on_finish(target, 끝 번호, 우리가 껐나)를 부른다."""

    def __init__(
        self,
        script: Path | None,
        on_finish: Callable[[str, int, bool], None],
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        log_file: Path = LOG_FILE,
    ) -> None:
        self._script = script
        self._on_finish = on_finish
        self._popen = popen
        self._log_file = log_file
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._cancelled = False

    @property
    def available(self) -> bool:
        return self._script is not None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._proc is not None

    def start(self, target: str) -> bool:
        """켰으면 True. 이미 켜져 있거나 도구가 없으면 False."""
        if self._script is None:
            return False
        with self._lock:
            if self._proc is not None:
                return False
            try:
                out = self._log_file.open("ab")
            except OSError:
                out = None  # 기록을 못 남겨도 가져오기는 한다
            try:
                proc = self._popen(
                    fetch_command(self._script, target),
                    cwd=str(self._script.parent),
                    stdout=subprocess.DEVNULL if out is None else out,
                    stderr=subprocess.STDOUT,
                )
            finally:
                if out is not None:
                    out.close()  # 자식이 물려받아 계속 쓴다
            self._proc = proc
            self._cancelled = False
        threading.Thread(target=self._watch, args=(proc, target), daemon=True).start()
        return True

    def cancel(self) -> bool:
        """켜져 있으면 Ctrl+C를 보낸다 (도구가 차·팔에 멈춤을 보내고 끝남). 보냈으면 True."""
        with self._lock:
            proc = self._proc
            if proc is None or self._cancelled:
                return False
            self._cancelled = True
        try:
            proc.send_signal(signal.SIGINT)
        except ValueError:
            proc.terminate()  # 윈도우(PC 시험)는 SIGINT를 못 보낸다
        except OSError:
            return False  # 이미 끝났다
        return True

    def _watch(self, proc: subprocess.Popen, target: str) -> None:
        while True:
            try:
                code = proc.wait(timeout=STOP_WAIT_S)
                break
            except subprocess.TimeoutExpired:
                with self._lock:
                    cancelled = self._cancelled
                if cancelled:
                    proc.kill()  # Ctrl+C를 받고도 안 끝남
        with self._lock:
            cancelled = self._cancelled
            self._proc = None
            self._cancelled = False
        self._on_finish(target, code, cancelled)
