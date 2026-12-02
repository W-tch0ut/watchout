"""팔이 물건을 잡는 동안(가져오기 3단계) 차 노드가 어떤 명령을 받을지 정한다 (#122).

바퀴는 차 노드(#82)만 돌린다. 잡는 동안 팔 프로그램은 차를 직접 움직이지 않고
차 노드에 move·turn·strafe를 부탁한다(source "arm"). 이 모듈은 그 약속만 판단하고,
모터·MQTT에는 접근하지 않는다. 그래서 차 없이 테스트할 수 있다.

약속 (성완님과 합의)
- 팔이 arm/status로 working을 보내면 "잡는 중"이 된다. done이 오면 끝난다.
- 잡는 중에는 팔(source "arm")의 이동 부탁만 받는다. 폰·워치의 다른 명령은 받지 않는다.
- 잡는 중이 아닐 때 온 팔의 이동 부탁은 받지 않는다 (팔이 아무 때나 차를 몰지 않게).
- stop은 누가 보내도, 언제든 받는다.
- working이 TIMEOUT_S 넘게 안 오면 팔 프로그램이 죽은 것으로 보고 멈춘 뒤 주도권을 되찾는다.
"""

from __future__ import annotations

from enum import Enum

from demo.protocol import ArmStatus, Command

ARM_SOURCE = "arm"
# 팔은 잡는 동안 몇 초마다 working을 보낸다. 이보다 오래 소식이 없으면 멈춘다 (성완님과 합의).
DEFAULT_TIMEOUT_S = 5.0
# 팔이 부탁할 수 있는 이동 명령
ARM_MOTION_CMDS = frozenset({"move", "turn", "strafe"})


class Gate(Enum):
    ACCEPT = "accept"
    BUSY = "busy"
    """팔이 잡는 중이라 받지 않음."""
    NOT_GRABBING = "not_grabbing"
    """팔이 잡는 중이 아닌데 팔이 이동을 부탁함."""


class ArmHandoff:
    """스레드 안전하지 않다. 노드에서 lock으로 감싸서 쓴다."""

    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self._timeout_s = timeout_s
        self._active = False
        self._heard_at = 0.0

    @property
    def active(self) -> bool:
        """팔이 지금 잡는 중인가."""
        return self._active

    def on_arm_status(self, status: ArmStatus, now: float) -> None:
        if status.state == "working":
            self._active = True
            self._heard_at = now
        elif status.state == "done":
            self._active = False

    def check(self, now: float) -> bool:
        """working이 끊겼으면 잡는 중을 끝내고 True를 돌려준다 (노드는 차를 멈춘다)."""
        if self._active and now - self._heard_at > self._timeout_s:
            self._active = False
            return True
        return False

    def decide(self, cmd: Command) -> Gate:
        if cmd.cmd == "stop":
            return Gate.ACCEPT
        from_arm = cmd.source == ARM_SOURCE
        if self._active:
            if from_arm and cmd.cmd in ARM_MOTION_CMDS:
                return Gate.ACCEPT
            return Gate.BUSY
        if from_arm:
            return Gate.NOT_GRABBING
        return Gate.ACCEPT

    def skip_obstacle_check(self, cmd: Command) -> bool:
        """팔이 잡는 동안 팔이 부탁한 이동이면 True (짧은 이동만 장애물 판단을 뺀다, motion.py)."""
        return self._active and cmd.source == ARM_SOURCE


def gate_message(gate: Gate) -> str:
    """받지 않은 명령에 대해 폰·팔에 보여 줄 말."""
    if gate is Gate.BUSY:
        return "팔이 물건을 잡는 중이라 지금은 멈춤만 받아요"
    if gate is Gate.NOT_GRABBING:
        return "팔이 잡는 중이 아니라 팔의 이동 부탁은 받지 않아요"
    return ""
