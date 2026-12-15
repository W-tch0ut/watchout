"""낙상 의심 → 다가가기 → 카메라 확인 → 결과 (#82).

순서만 정하고, 실제 일(다가가기, 사진 찍기, 결과 보내기)은 FallCheckSteps로 받아서 한다.
그래서 차·카메라·MQTT 없이 가짜 함수로 테스트할 수 있다.

1. "사용자에게 가는 중" → 다가가기 (끝날 때까지 기다림)
2. "카메라로 확인 중" → 사진 한 장 → 잠깐 뒤 한 장 더 (움직임 비교용)
3. 쓰러짐 판단 (지금은 데모 auto/ask/deny/none. 실제 비전 AI는 #46이 FallJudge 자리에 들어온다)
4. 결과를 폰에 보낸다. 받은 ts·impact_g는 그대로 돌려준다.
   **쓰러짐이 확정일 때만** 움직임 여부와 작은 사진(320×240 JPEG)을 넣는다.
   판단하지 못했거나(비전 없음) 확인하다 오류가 나면 "checked": false를 보낸다 (#262).
   폰은 그것을 "아님"이 아니라 "확인 못 한 낙상 의심"으로 보호자에게 알린다 (#257).

지키는 것
- 영상은 차 안에서만 본다. 사진은 디스크에 저장하지 않고, 확정일 때만 폰에 보낸다.
- 로봇카는 문자를 보내지 않는다. 보호자 알림·문자·119 시뮬레이션은 폰이 한다 (CLAUDE.md 팀 결정).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from demo import protocol

PHOTO_SIZE = (320, 240)  # 폰 알림에 넣는 사진 크기 (너비, 높이)
JPEG_QUALITIES = (70, 50, 30)  # 500KB를 넘으면 화질을 낮춰 다시 만든다
MOVE_CHECK_GAP_S = 1.0  # 움직임 비교용 두 사진 사이 시간
# 움직임 판단: 작게 줄인 흑백 사진에서 밝기가 PIXEL_DIFF 넘게 바뀐 칸이
# CHANGED_RATIO 넘으면 "움직임".
# 비전 AI(#46)가 생기기 전 임시 기준이다. 실제 쓰러진 사람으로 맞춘 값이 아니다.
PIXEL_DIFF = 25
CHANGED_RATIO = 0.02
_SMALL = (80, 60)

MSG_CONFIRMED = "로봇카 카메라로 쓰러짐 확인"
MSG_NOT_FALLEN = "쓰러진 모습이 보이지 않았어요"
MSG_UNCHECKED = "로봇카가 카메라로 판단하지 못했어요"
MSG_FAILED = "로봇카가 확인하다 문제가 생겼어요"


class FallJudge(Protocol):
    """쓰러짐 판단을 끼우는 자리. 사진이 없으면 frame은 None.

    쓰러짐이면 True, 아니면 False, 판단하지 못했으면 None.
    """

    def judge(self, frame: np.ndarray | None) -> bool | None: ...


class DemoJudge:
    """비전 AI(#46) 전의 데모 판단.

    auto: 항상 쓰러짐, deny: 항상 아님, none: 항상 판단 못 함, ask: 콘솔에서 y/n
    (입력 창 없이 켜면 판단 못 함).
    """

    MODES = ("auto", "ask", "deny", "none")

    def __init__(self, mode: str, ask: Callable[[str], str] = input) -> None:
        if mode not in self.MODES:
            raise ValueError(f"mode must be one of {self.MODES}")
        self.mode = mode
        self._ask = ask

    def judge(self, frame: np.ndarray | None) -> bool | None:
        if self.mode == "auto":
            return True
        if self.mode == "deny":
            return False
        if self.mode == "none":
            return None
        try:
            answer = self._ask("🧠 카메라에 쓰러진 사람이 보이나요? [y/n] ")
        except EOFError:  # 입력 창 없이 켬 (자동 실행): 멈추지 않고 판단 못 함 (#262)
            return None
        return answer.strip().lower().startswith("y")


@dataclass
class FallCheckSteps:
    """낙상 확인에 필요한 실제 일들. 노드가 채우고, 테스트는 가짜를 넣는다."""

    status: Callable[[str, str], None]
    """폰에 상태 보내기 (state, msg)"""
    approach: Callable[[], None]
    """사용자에게 다가가기. 다 갈 때까지(도착·시간 끝·멈춤) 돌아오지 않는다."""
    capture: Callable[[], np.ndarray | None]
    """카메라 최신 사진 (BGR). 없으면 None."""
    sleep: Callable[[float], None]
    publish_result: Callable[[str], None]
    """fall/result 메시지 보내기"""
    encode_photo: Callable[[np.ndarray], bytes | None]


def run_fall_check(event: protocol.FallEvent, judge: FallJudge, steps: FallCheckSteps) -> str:
    """낙상 확인을 끝까지 하고, 보낸 결과 메시지를 돌려준다.

    도중에 예외가 나도 결과는 꼭 보낸다(checked:false, #262). 안 보내면 폰은 5분 기다리다 잊고
    보호자는 아무것도 모른다. 예외는 그 뒤 그대로 올려 보낸다(부른 쪽이 차를 멈추고 기록).
    """
    sent = False
    try:
        payload = _check(event, judge, steps)
        steps.publish_result(payload)
        sent = True
        return payload
    except Exception:
        if not sent:
            steps.publish_result(
                protocol.fall_result(False, MSG_FAILED, event=event, checked=False)
            )
        raise
    finally:
        steps.status("idle", "대기 중")


def _check(event: protocol.FallEvent, judge: FallJudge, steps: FallCheckSteps) -> str:
    """다가가서 보고 판단한 결과 메시지 (아직 보내지 않음)."""
    steps.status("moving", "사용자에게 가는 중")
    steps.approach()
    steps.status("checking", "카메라로 확인 중")
    first = steps.capture()
    verdict = judge.judge(first)
    if verdict is None:
        return protocol.fall_result(False, MSG_UNCHECKED, event=event, checked=False)
    if not verdict:
        return protocol.fall_result(False, MSG_NOT_FALLEN, event=event)
    steps.sleep(MOVE_CHECK_GAP_S)
    second = steps.capture()
    moving = is_moving(first, second) if first is not None and second is not None else None
    photo = second if second is not None else first
    jpeg = steps.encode_photo(photo) if photo is not None else None
    return protocol.fall_result(True, MSG_CONFIRMED, event=event, moving=moving, photo_jpeg=jpeg)


def describe_result(payload: str) -> str:
    """보낸 결과를 로그용 한 줄로 요약한다. 사진 내용은 넣지 않고 크기만 적는다.

    예) "confirmed=True, moving=False, photo=14KB" / "confirmed=True, moving=None, photo=none"
    사진이 빠졌으면 카메라 컬러 영상을 못 받은 것이다 (사진·움직임 둘 다 none).
    """
    data = json.loads(payload)
    photo = data.get("photo_b64")
    size = f"{len(photo) * 3 // 4 // 1024}KB" if photo else "none"
    return f"confirmed={data.get('confirmed')}, moving={data.get('moving')}, photo={size}"


def _gray_small(frame: np.ndarray) -> np.ndarray:
    """작은 흑백 사진 (평균 내며 줄이기). OpenCV 없이 numpy만 쓴다."""
    gray = frame.astype(np.float32)
    if gray.ndim == 3:
        gray = gray.mean(axis=2)
    h, w = gray.shape
    sw, sh = _SMALL
    bh, bw = max(h // sh, 1), max(w // sw, 1)
    gray = gray[: (h // bh) * bh, : (w // bw) * bw]
    return gray.reshape(h // bh, bh, w // bw, bw).mean(axis=(1, 3))


def is_moving(first: np.ndarray, second: np.ndarray) -> bool:
    """두 사진 사이에 화면이 바뀌었는지 (사람이 움직였는지)의 임시 판단."""
    a, b = _gray_small(first), _gray_small(second)
    if a.shape != b.shape:
        return False
    changed = np.abs(a - b) > PIXEL_DIFF
    return bool(changed.mean() > CHANGED_RATIO)


def bgr_from_buffer(data: bytes, width: int, height: int, step: int, encoding: str) -> np.ndarray:
    """ROS 컬러 사진 메시지 내용 → (높이, 너비, 3) BGR 배열."""
    if encoding not in ("bgr8", "rgb8"):
        raise ValueError(f"unsupported color encoding: {encoding}")
    if step < width * 3 or len(data) < step * height:
        raise ValueError("image buffer too small")
    rows = np.frombuffer(data, dtype=np.uint8, count=step * height).reshape(height, step)
    frame = rows[:, : width * 3].reshape(height, width, 3)
    if encoding == "rgb8":
        frame = frame[:, :, ::-1]
    return np.ascontiguousarray(frame)


def encode_small_jpeg(frame: np.ndarray) -> bytes | None:
    """폰에 보낼 작은 사진 (320×240 JPEG, 500KB 이하). OpenCV가 없으면 None (사진 없이 보낸다)."""
    try:
        import cv2
    except ImportError:
        return None
    small = cv2.resize(frame, PHOTO_SIZE, interpolation=cv2.INTER_AREA)
    for quality in JPEG_QUALITIES:
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok and len(buf) <= protocol.MAX_PHOTO_BYTES:
            return buf.tobytes()
    return None
