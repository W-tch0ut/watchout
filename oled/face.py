"""로봇카 상태 → 펫 표정과 상태 글자 → 화면에 그릴 도형 목록.

이 파일은 화면 기기나 Pillow 없이 돌아간다 (PC에서 pytest로 시험).
- 상태 이름은 차 노드가 보내는 watchout/cars/{id}/status의 state와 같다
  (voice/announcer.py와 같은 이름).
- 그리는 일은 oled/draw.py가, 실제 화면(SPI)은 oled/display.py가 맡는다.

화면은 128x64 흑백이다. 위 48줄에 눈, 아래 16줄에 상태 글자를 쓴다.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum

WIDTH = 128
HEIGHT = 64
FACE_HEIGHT = 48  # 눈을 그리는 위쪽 영역. 아래 16줄은 상태 글자

WHITE = 1  # 켜진 점
BLACK = 0  # 꺼진 점 (흰 도형 일부를 지울 때)

BLINK_EVERY_S = 4.0  # 몇 초마다 눈을 깜빡일지
BLINK_FOR_S = 0.15  # 눈을 감고 있는 시간
LOOK_EVERY_S = 1.5  # 바쁠 때 눈동자를 좌우로 옮기는 간격


class Mood(Enum):
    NORMAL = "normal"  # 기본: 동그란 눈
    HAPPY = "happy"  # 웃는 눈 ^ ^
    BUSY = "busy"  # 일하는 중: 윗부분이 평평한 눈, 좌우로 둘러봄
    SURPRISED = "surprised"  # 멈춤: 크게 뜬 눈
    WORRIED = "worried"  # 낙상 확인·알림: 눈썹이 안쪽으로 올라감
    SAD = "sad"  # 못 찾음: 처진 반쯤 감은 눈
    SLEEPY = "sleepy"  # 연결 끊김·차 프로그램 꺼짐: 감은 눈 - -


@dataclass(frozen=True)
class Look:
    """상태 하나의 모습: 표정 + 한국어 글자 + 영어 글자 (한글 글꼴이 없을 때)."""

    mood: Mood
    ko: str
    en: str


# 차 노드 상태(state) → 모습. 지금 차 노드가 보내는 것은 idle·moving·arrived·stopped·checking이고,
# 나머지는 voice/announcer.py STATE_PHRASES에 미리 정해 둔 이름이다.
STATE_LOOKS: dict[str, Look] = {
    "idle": Look(Mood.NORMAL, "쉬는 중", "idle"),
    "moving": Look(Mood.BUSY, "가는 중", "moving"),
    "approaching": Look(Mood.BUSY, "다가가는 중", "approaching"),
    "searching": Look(Mood.BUSY, "찾는 중", "searching"),
    "following": Look(Mood.BUSY, "따라가는 중", "following"),
    "grabbing": Look(Mood.BUSY, "집는 중", "grabbing"),
    "delivering": Look(Mood.BUSY, "가져가는 중", "delivering"),
    "arrived": Look(Mood.HAPPY, "도착!", "arrived"),
    "not_found": Look(Mood.SAD, "못 찾았어요", "not found"),
    "stopped": Look(Mood.SURPRISED, "멈춤", "stopped"),
    "checking": Look(Mood.WORRIED, "괜찮으세요?", "are you ok?"),
    # 119는 실제로 연락하지 않는다. 글자도 가족 알림만 말한다.
    "alert_sent": Look(Mood.WORRIED, "가족에게 알림", "family alerted"),
}

WAITING = Look(Mood.NORMAL, "기다리는 중", "waiting")  # 아직 상태를 못 받음
NO_BROKER = Look(Mood.SLEEPY, "연결 끊김", "no mqtt")  # MQTT 방송국과 끊김
CAR_OFF = Look(Mood.SLEEPY, "차 꺼짐", "car off")  # 차 노드가 {"online": false}

MAX_LABEL_CHARS = 16  # 모르는 상태 이름을 그대로 쓸 때 화면 폭에 맞춰 자르는 길이


def look_for(state: str | None, connected: bool, car_online: bool | None) -> Look:
    """지금 보여 줄 모습. 연결 문제가 상태보다 먼저다 (끊겼으면 마지막 상태는 믿을 수 없다)."""
    if not connected:
        return NO_BROKER
    if car_online is False:
        return CAR_OFF
    if state is None:
        return WAITING
    if state in STATE_LOOKS:
        return STATE_LOOKS[state]
    short = state[:MAX_LABEL_CHARS]
    return Look(Mood.NORMAL, short, short)  # 모르는 상태: 이름만 보여 준다


@dataclass(frozen=True)
class Shape:
    """화면에 그릴 도형 하나. xy는 Pillow ImageDraw와 같은 좌표다.

    - "ellipse"·"rect": xy = (왼쪽, 위, 오른쪽, 아래), filled면 속을 칠한다
    - "line": xy = (x1, y1, x2, y2, ...) 꺾은선, width는 굵기
    """

    kind: str
    xy: tuple[int, ...]
    color: int = WHITE
    filled: bool = True
    width: int = 1


@dataclass(frozen=True)
class Frame:
    """화면 한 장: 눈 도형들 + 상태 글자."""

    shapes: tuple[Shape, ...]
    label_ko: str
    label_en: str

    def label(self, has_korean_font: bool) -> str:
        return self.label_ko if has_korean_font else self.label_en


# 눈 위치와 크기 (위쪽 48줄 안)
EYE_W = 24
EYE_H = 28
EYE_Y = 10  # 눈 위쪽 끝
LEFT_EYE_X = 28  # 왼쪽 눈 왼쪽 끝
RIGHT_EYE_X = 76  # 오른쪽 눈 왼쪽 끝


def _eye_box(x: int, dx: int = 0) -> tuple[int, int, int, int]:
    return (x + dx, EYE_Y, x + dx + EYE_W, EYE_Y + EYE_H)


def _closed_eye(x: int) -> Shape:
    mid = EYE_Y + EYE_H // 2
    return Shape("line", (x, mid, x + EYE_W, mid), width=3)


def is_blinking(t: float) -> bool:
    """t초일 때 눈을 감고 있는지. BLINK_EVERY_S마다 BLINK_FOR_S 동안 감는다."""
    return (t % BLINK_EVERY_S) < BLINK_FOR_S


def look_offset(t: float) -> int:
    """바쁠 때 눈 전체를 좌우로 옮기는 양: 왼쪽(-4) → 가운데(0) → 오른쪽(+4) → 가운데 반복."""
    step = int(t // LOOK_EVERY_S) % 4
    return (-4, 0, 4, 0)[step]


def _eyes(mood: Mood, t: float) -> list[Shape]:
    xs = (LEFT_EYE_X, RIGHT_EYE_X)

    if mood is Mood.SLEEPY:
        return [_closed_eye(x) for x in xs]

    if mood is Mood.HAPPY:  # ^ ^ : 깜빡이지 않는다
        bottom = EYE_Y + EYE_H - 6
        top = EYE_Y + 6
        return [
            Shape("line", (x, bottom, x + EYE_W // 2, top, x + EYE_W, bottom), width=3) for x in xs
        ]

    # 아래 표정들은 눈을 뜨고 있어서 가끔 깜빡인다
    if is_blinking(t):
        return [_closed_eye(x) for x in xs]

    shapes: list[Shape] = []

    if mood is Mood.SURPRISED:  # 테두리만 있는 큰 눈 + 작은 눈동자
        for x in xs:
            big = (x - 2, EYE_Y - 4, x + EYE_W + 2, EYE_Y + EYE_H + 2)
            shapes.append(Shape("ellipse", big, filled=False, width=2))
            cx, cy = x + EYE_W // 2, EYE_Y + EYE_H // 2 - 1
            shapes.append(Shape("ellipse", (cx - 4, cy - 4, cx + 4, cy + 4)))
        return shapes

    if mood is Mood.BUSY:  # 윗부분을 검게 덮어 평평한 눈 → 집중한 얼굴, 좌우로 둘러봄
        dx = look_offset(t)
        for x in xs:
            left, top, right, _ = _eye_box(x, dx)
            shapes.append(Shape("ellipse", _eye_box(x, dx)))
            shapes.append(Shape("rect", (left, top, right, top + EYE_H // 3), color=BLACK))
        return shapes

    # 눈썹: (바깥 끝 x, 안쪽 끝 x). 왼쪽 눈은 바깥이 왼쪽, 오른쪽 눈은 바깥이 오른쪽이다.
    brows = (
        (LEFT_EYE_X, LEFT_EYE_X + EYE_W),
        (RIGHT_EYE_X + EYE_W, RIGHT_EYE_X),
    )

    if mood is Mood.SAD:  # 위쪽 절반을 덮은 처진 눈 + 바깥 끝이 내려간 눈썹
        for x, (outer, inner) in zip(xs, brows, strict=True):
            left, top, right, _ = _eye_box(x)
            shapes.append(Shape("ellipse", _eye_box(x)))
            shapes.append(Shape("rect", (left, top, right, top + EYE_H // 2), color=BLACK))
            shapes.append(Shape("line", (inner, top + 6, outer, top + 12), width=2))
        return shapes

    if mood is Mood.WORRIED:  # 조금 작은 동그란 눈 + 안쪽 끝이 올라간 눈썹
        for x, (outer, inner) in zip(xs, brows, strict=True):
            shapes.append(Shape("ellipse", (x + 2, EYE_Y + 4, x + EYE_W - 2, EYE_Y + EYE_H)))
            shapes.append(Shape("line", (outer, EYE_Y + 2, inner, EYE_Y - 4), width=2))
        return shapes

    return [Shape("ellipse", _eye_box(x)) for x in xs]  # NORMAL


def make_frame(look: Look, t: float) -> Frame:
    """모습 + 시각(초) → 화면 한 장. 같은 모습이라도 t에 따라 깜빡임·둘러보기가 바뀐다."""
    return Frame(tuple(_eyes(look.mood, t)), look.ko, look.en)


class FaceModel:
    """MQTT로 받은 소식을 모아 두고, 지금 그릴 화면을 만든다.

    MQTT 콜백(다른 스레드)이 on_*()를 부르고, 화면 루프가 frame()을 부르므로 잠금을 쓴다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: str | None = None
        self._connected = False
        self._car_online: bool | None = None

    def on_connected(self, connected: bool) -> None:
        with self._lock:
            self._connected = connected

    def on_state(self, state: str) -> None:
        with self._lock:
            self._state = state

    def on_online(self, online: bool) -> None:
        with self._lock:
            self._car_online = online
            if not online:
                self._state = None  # 차가 꺼졌으면 마지막 상태는 지난 이야기다

    def look(self) -> Look:
        with self._lock:
            return look_for(self._state, self._connected, self._car_online)

    def frame(self, t: float) -> Frame:
        return make_frame(self.look(), t)
