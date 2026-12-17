"""로봇카 상태 → 펫 표정과 상태 글자 → 화면에 그릴 도형 목록.

이 파일은 화면 기기나 Pillow 없이 돌아간다 (PC에서 pytest로 시험).
- 상태 이름은 차 노드가 보내는 watchout/cars/{id}/status의 state와 같다
  (voice/announcer.py와 같은 이름).
- 그리는 일은 oled/draw.py가, 실제 화면(SPI)은 oled/display.py가 맡는다.

화면은 128x64 흑백이다. 위 48줄에 눈, 아래 16줄에 상태 글자를 쓴다.
"""

from __future__ import annotations

import threading
import time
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
# 집에 들어가 서면 차는 arrived("집에 도착했어요")를 한 번 보내고 다음 일까지 아무것도 안 보낸다.
# 그래서 OLED만의 상태 DOCKED로 받아 "도착!"을 잠깐 보인 뒤 쉬는 중으로 바꾼다 (2026-12-15 사용자)
DOCKED = "docked"
DOCKED_HAPPY_S = 3.0
# 물어와 건네기 (#304): 팔 서비스는 release를 받으면 사람 쪽으로 천천히 다 뻗고(약 10.5초,
# #304 실물) 4초 뒤 집게를 연다. 다 뻗었다는 소식은 따로 오지 않아서, OLED가 차 → 팔 release를
# 들은 때부터 시간을 재어 다 뻗을 무렵 "가져가 주세요"를 띄운다(집게가 열리기 전에 보이게,
# 2026-12-16 사용자: 소리 대신 화면으로). 팔이 끝났다고 답하거나(done) 멈춤이 오면 내린다.
HANDOVER_ASK_AFTER_S = 10.0  # release부터 이만큼 뒤 "가져가 주세요" (다 뻗기 10.5초보다 조금 앞)
HANDOVER_MAX_S = 60.0  # 답을 놓쳐도 이만큼 지나면 내린다 (팔 서비스 release 최대 시간 60초)
HANDOVER_BOB_S = 0.5  # 가져가 주세요 눈이 위아래로 통통 튀는 간격
# 건네기 답 (arm/arm_service.py _do_release): id를 몰라도 이 답이면 건네기가 끝난 것이다
HANDOVER_RESULTS = ("released", "holding")
GRAB_RESULTS = ("picked",)  # 집기 답: 잡았어요 (실패는 그 명령 id의 done으로 내린다)
GRAB_MAX_S = 90.0  # 집는 중: 답을 놓쳐도 이만큼 뒤 내린다 (팔 서비스 grab 최대 시간 90초)
# 멈춘 까닭 표정을 보이는 시간. 그 뒤엔 쉬는 중 (폰 "다시 하기" 카드도 60초, #269 RETRY_VALID_S)
REASON_SHOW_S = 60.0
BATTERY_CHARGE = 10  # 이 % 이하인데 쉬는 중이면 "충전해 주세요"
# 팔 서비스 (#123)는 켜져 있으면 2초마다 arm/status로 ready·working을 보낸다. 이만큼 아무 소식이
# 없으면(MQTT에 붙은 뒤 한 번도 못 들었어도) 팔 서비스가 꺼진 것으로 보고 쉬는 중에 "팔 꺼짐".
ARM_SILENT_S = 10.0
DRIVE_FRESH_S = 0.6  # 조이스틱 drive가 이보다 오래되면 눈을 가운데로 (폰은 0.15초마다 보냄)
DRIVE_EYE_DX = 6  # 조종 중 눈을 옆으로 옮기는 양
DRIVE_EYE_DY = 3  # 조종 중 눈을 위(앞)·아래(뒤)로 옮기는 양
# 출동 영상 녹화 (#199): 낙상 신호부터 최대 5분 (car/dispatch_recorder.py CLIP_S) + 여유
RECORD_MAX_S = 310.0
RECORD_AFTER_FALL_S = 10.0  # 낙상 신호 뒤 이 안에 손목 카메라가 켜지면 녹화로 본다
WATCH_MAX_S = 600.0  # 보호자 보는 중 표시: 카메라 끄기를 놓쳐도 이만큼 뒤 지운다
# 일하는 중 잠깐 서면 차는 idle("대기 중" 등)을 보낸다: 물어와는 차 쪽 도구가 명령을 하나씩 보내
# 단계마다 idle이 오고, 그때마다 "쉬는 중"이 깜빡였다 (2026-12-16 사용자). 그래서 일하던 중의
# 까닭 없는 idle은 이만큼 앞 모습을 그대로 두고, 그 안에 다음 일이 오면 쉬는 중을 보이지 않는다.
IDLE_HOLD_S = 6.0
# 물어와 (폰 → 차 grab): 끝(팔 건네기 답·멈춤)까지 쉬는 중을 보이지 않는다. 폰 FETCH_MAX_MS와 같음
FETCH_MAX_S = 180.0
SHOW_SWAP_S = 1.6  # 재롱잔치 표정 바꾸는 간격: 재롱 음악 150BPM 4박 = 1마디 (car/show.py SHOW_BPM)


class Mood(Enum):
    NORMAL = "normal"  # 기본: 동그란 눈
    HAPPY = "happy"  # 웃는 눈 ^ ^
    BUSY = "busy"  # 일하는 중: 윗부분이 평평한 눈, 좌우로 둘러봄
    SURPRISED = "surprised"  # 멈춤: 크게 뜬 눈
    WORRIED = "worried"  # 낙상 확인·알림: 눈썹이 안쪽으로 올라감
    SAD = "sad"  # 못 찾음: 처진 반쯤 감은 눈
    SLEEPY = "sleepy"  # 연결 끊김·차 프로그램 꺼짐: 감은 눈 - -
    SHOW = "show"  # 재롱잔치: 하트 눈 ↔ 웃는 눈 + 음표를 박자에 맞춰 번갈아
    OFFER = "offer"  # 건네기: 웃는 눈 ^ ^ 이 위아래로 통통
    ESTOP = "estop"  # 강제 정지: X X 눈
    HOME = "home"  # 집에 가는 중: 동그란 눈 + 왼쪽 위 집 그림
    DRIVE = "drive"  # 조이스틱 조종 중: 가는 쪽으로 눈이 쏠림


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
    "moving": Look(Mood.NORMAL, "가는 중", "moving"),
    "approaching": Look(Mood.NORMAL, "다가가는 중", "approaching"),
    "searching": Look(Mood.BUSY, "찾는 중", "searching"),
    "following": Look(Mood.NORMAL, "따라가는 중", "following"),
    "grabbing": Look(Mood.BUSY, "집는 중", "grabbing"),
    "delivering": Look(Mood.NORMAL, "가져가는 중", "delivering"),
    "arrived": Look(Mood.HAPPY, "도착!", "arrived"),
    "not_found": Look(Mood.SAD, "못 찾았어요", "not found"),
    "stopped": Look(Mood.SURPRISED, "멈춤", "stopped"),
    "checking": Look(Mood.WORRIED, "괜찮으세요?", "are you ok?"),
    # 119는 실제로 연락하지 않는다. 글자도 가족 알림만 말한다.
    "alert_sent": Look(Mood.WORRIED, "가족에게 알림", "family alerted"),
    "show": Look(Mood.SHOW, "", ""),  # 재롱 1·2 (#252): 글자 없이 표정만 (2026-12-15 사용자)
    "hello_watchout": Look(Mood.NORMAL, "hello WatchOut", "hello WatchOut"),  # 인사·시연용
}

WAITING = Look(Mood.NORMAL, "기다리는 중", "waiting")  # 아직 상태를 못 받음
NO_BROKER = Look(Mood.SLEEPY, "연결 끊김", "no mqtt")  # MQTT 방송국과 끊김
CAR_OFF = Look(Mood.SLEEPY, "차 꺼짐", "car off")  # 차 노드가 {"online": false}
# 팔이 사람 쪽으로 뻗는 동안 (release부터 HANDOVER_ASK_AFTER_S까지): "가는 중" 대신
# (2026-12-17 사용자)
HANDOVER_WAIT = Look(Mood.NORMAL, "기다려 주세요", "please wait")
HANDOVER = Look(Mood.OFFER, "가져가 주세요", "take it")  # 팔이 물건을 다 내밀었을 때
GRABBING = STATE_LOOKS["grabbing"]  # 팔이 물건을 잡는 동안 (차 → 팔 grab)
GOING_HOME = Look(Mood.HOME, "집에 가는 중", "going home")
DRIVING = Look(Mood.DRIVE, "조종 중", "driving")
CHARGE = Look(Mood.SLEEPY, "충전해 주세요", "charge me")
ARM_OFF = Look(Mood.SLEEPY, "팔 꺼짐", "arm off")  # 팔 서비스 소식이 끊김 (쉬는 중에만)
WATCHED_LABEL = ("보호자가 보는 중", "guardian watching")  # 보호자 실시간 영상 (#200)

# 멈춘 까닭 (#269 status의 reason, demo/protocol.py STOP_REASONS) → 모습.
# fall_check는 낙상 확인(checking) 표정을 그대로 쓴다.
REASON_LOOKS: dict[str, Look] = {
    "obstacle": Look(Mood.SURPRISED, "앞이 막혔어요", "blocked"),
    "wheel_stuck": Look(Mood.SURPRISED, "바퀴가 막혔어요", "wheel stuck"),
    "lost_person": Look(Mood.SAD, "주인을 놓쳤어요", "lost owner"),
    "beacon_not_found": Look(Mood.SAD, "빛을 못 찾았어요", "no light"),
    "lost_object": Look(Mood.SAD, "물건을 못 찾았어요", "no object"),
    "grab_failed": Look(Mood.SAD, "못 잡았어요", "grab failed"),
    "out_of_reach": Look(Mood.SAD, "팔이 안 닿아요", "out of reach"),
    "marker_not_found": Look(Mood.SAD, "집을 못 찾았어요", "no home"),
    "timeout": Look(Mood.SAD, "시간이 다 됐어요", "timeout"),
    "estop": Look(Mood.ESTOP, "강제 정지", "e-stop"),
    "link_lost": Look(Mood.SLEEPY, "폰 연결 끊김", "phone lost"),
    # wifi_lost는 OLED만의 이름이다 (link_lost 중 차 와이파이 wlan0이 내려감)
    "wifi_lost": Look(Mood.SLEEPY, "와이파이 끊김", "wifi lost"),
    "arm_no_reply": Look(Mood.WORRIED, "팔 응답 없음", "arm no reply"),
    "stop_unconfirmed": Look(Mood.WORRIED, "팔 멈춤 확인 필요", "arm stop?"),
    "sensor_unavailable": Look(Mood.WORRIED, "센서를 못 써요", "sensor error"),
}
REASON_PREFIX = "reason:"  # FaceModel 안의 상태 이름: "reason:obstacle"
# OLED만의 상태 이름 (mqtt_face가 차 status의 msg를 보고 고른다)
DRIVING_STATE = "driving"  # msg가 "🎮 조종 중" (car/motion.py DRIVE_LABEL)
HOME_STATE = "going_home"  # 집 가기 중 ("집으로 돌아가요", "집 앞으로 가는 중" 등)

MAX_LABEL_CHARS = 16  # 모르는 상태 이름을 그대로 쓸 때 화면 폭에 맞춰 자르는 길이


def look_for(state: str | None, connected: bool, car_online: bool | None) -> Look:
    """지금 보여 줄 모습. 연결 문제가 상태보다 먼저다 (끊겼으면 마지막 상태는 믿을 수 없다)."""
    if not connected:
        return NO_BROKER
    if car_online is False:
        return CAR_OFF
    if state is None:
        # 상태는 retained가 아니라서 화면을 켠 뒤 차가 다음 일을 할 때까지 안 온다.
        # 차가 켜져 있다고(retained online) 알면 쉬는 중으로 본다 (2026-12-15 실물)
        return STATE_LOOKS["idle"] if car_online else WAITING
    if state in STATE_LOOKS:
        return STATE_LOOKS[state]
    short = state[:MAX_LABEL_CHARS]
    return Look(Mood.NORMAL, short, short)  # 모르는 상태: 이름만 보여 준다


@dataclass(frozen=True)
class Shape:
    """화면에 그릴 도형 하나. xy는 Pillow ImageDraw와 같은 좌표다.

    - "ellipse"·"rect": xy = (왼쪽, 위, 오른쪽, 아래), filled면 속을 칠한다
    - "line": xy = (x1, y1, x2, y2, ...) 꺾은선, width는 굵기
    - "polygon": xy = (x1, y1, x2, y2, ...) 꼭짓점들, 속을 칠한다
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


def _heart(x: int) -> list[Shape]:
    """눈 자리(왼쪽 끝 x)에 하트: 위쪽 동그라미 둘 + 아래로 뾰족한 세모."""
    r = EYE_W // 4  # 6
    top = EYE_Y + 2
    return [
        Shape("ellipse", (x, top, x + 2 * r, top + 2 * r)),
        Shape("ellipse", (x + 2 * r, top, x + 4 * r, top + 2 * r)),
        Shape("polygon", (x, top + r + 1, x + 4 * r, top + r + 1, x + 2 * r, top + EYE_W)),
    ]


def _note(x: int, y: int) -> list[Shape]:
    """음표 ♪ 하나: 머리(타원) + 기둥 + 꼬리. (x, y)는 기둥 꼭대기 왼쪽."""
    return [
        Shape("ellipse", (x, y + 8, x + 6, y + 13)),
        Shape("line", (x + 6, y, x + 6, y + 11), width=2),
        Shape("line", (x + 6, y, x + 10, y + 3), width=2),
    ]


def show_shapes(t: float) -> list[Shape]:
    """재롱잔치: SHOW_SWAP_S마다 하트 눈 ↔ 웃는 눈 + 음표 (2026-12-15 사용자가 후보 A·F 고름)."""
    if int(t // SHOW_SWAP_S) % 2 == 0:
        return _heart(LEFT_EYE_X) + _heart(RIGHT_EYE_X)
    bottom, top = EYE_Y + EYE_H - 6, EYE_Y + 6
    shapes = [
        Shape("line", (x, bottom, x + EYE_W // 2, top, x + EYE_W, bottom), width=3)
        for x in (LEFT_EYE_X, RIGHT_EYE_X)
    ]
    return shapes + _note(8, 14) + _note(108, 24)


def offer_shapes(t: float) -> list[Shape]:
    """건네기: 웃는 눈 ^ ^ 이 HANDOVER_BOB_S마다 2줄 위아래로 통통 (2026-12-16 사용자: ▼는 뺌)."""
    dy = -2 if int(t // HANDOVER_BOB_S) % 2 == 0 else 0
    bottom, top = EYE_Y + EYE_H - 6 + dy, EYE_Y + 6 + dy
    return [
        Shape("line", (x, bottom, x + EYE_W // 2, top, x + EYE_W, bottom), width=3)
        for x in (LEFT_EYE_X, RIGHT_EYE_X)
    ]


def estop_shapes() -> list[Shape]:
    """강제 정지: 눈 자리에 X X."""
    shapes = []
    for x in (LEFT_EYE_X, RIGHT_EYE_X):
        top, bottom = EYE_Y + 4, EYE_Y + EYE_H - 4
        shapes.append(Shape("line", (x + 2, top, x + EYE_W - 2, bottom), width=3))
        shapes.append(Shape("line", (x + 2, bottom, x + EYE_W - 2, top), width=3))
    return shapes


def house_icon() -> list[Shape]:
    """왼쪽 위 작은 집: 지붕 세모 + 몸통 네모."""
    return [
        Shape("polygon", (4, 5, 10, 0, 16, 5)),
        Shape("rect", (6, 5, 14, 10), filled=False),
    ]


def camera_icon() -> list[Shape]:
    """왼쪽 위 작은 카메라 (보호자 실시간 영상): 몸통 + 오른쪽 렌즈 나팔."""
    return [
        Shape("rect", (4, 2, 14, 8), filled=False),
        Shape("polygon", (15, 4, 19, 2, 19, 8, 15, 6)),
    ]


def rec_dot(t: float) -> list[Shape]:
    """왼쪽 위 녹화 표시 ●: 1초마다 껐다 켰다."""
    return [Shape("ellipse", (4, 1, 11, 8))] if int(t) % 2 == 0 else []


def _eyes(mood: Mood, t: float, drive: tuple[int, int] = (0, 0)) -> list[Shape]:
    xs = (LEFT_EYE_X, RIGHT_EYE_X)

    if mood is Mood.SLEEPY:
        return [_closed_eye(x) for x in xs]

    if mood is Mood.SHOW:  # 박자에 맞춰 바뀌니 따로 깜빡이지 않는다
        return show_shapes(t)

    if mood is Mood.OFFER:  # 통통 튀니 따로 깜빡이지 않는다
        return offer_shapes(t)

    if mood is Mood.ESTOP:
        return estop_shapes()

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

    if mood is Mood.HOME:  # 동그란 눈 + 집 그림
        return [Shape("ellipse", _eye_box(x)) for x in xs] + house_icon()

    if mood is Mood.DRIVE:  # 조종하는 쪽으로 눈이 쏠린다 (dx: 오른쪽 +, dy: 아래 +)
        dx, dy = drive
        top = EYE_Y + dy
        return [Shape("ellipse", (x + dx, top, x + dx + EYE_W, top + EYE_H)) for x in xs]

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


# 오른쪽 위 배터리 그림 (눈 위쪽 10줄 안): 몸통 16×8 + 오른쪽 꼭지 2×4
BATTERY_BOX = (108, 0, 123, 7)
BATTERY_NUB = (124, 2, 125, 5)
BATTERY_FILL_X = (110, 121)  # 안쪽 칸 가로 범위 (12칸)
BATTERY_FILL_Y = (2, 5)
BATTERY_LOW = 20  # 이 % 이하면 1초마다 깜빡여 충전하라고 알린다
BATTERY_STALE_S = 60.0  # 이만큼 새 값이 없으면 모르는 것으로 보고 그리지 않는다


def battery_shapes(percent: int, t: float) -> list[Shape]:
    """배터리 그림. 남은 %만큼 안쪽을 채운다. 낮으면 1초마다 껐다 켰다."""
    if percent <= BATTERY_LOW and int(t) % 2 == 1:
        return []
    shapes = [Shape("rect", BATTERY_BOX, filled=False), Shape("rect", BATTERY_NUB)]
    left, right = BATTERY_FILL_X
    cells = round((right - left + 1) * max(0, min(100, percent)) / 100)
    if cells > 0:
        top, bottom = BATTERY_FILL_Y
        shapes.append(Shape("rect", (left, top, left + cells - 1, bottom)))
    return shapes


def make_frame(
    look: Look,
    t: float,
    battery: int | None = None,
    *,
    drive: tuple[int, int] = (0, 0),
    recording: bool = False,
    watched: bool = False,
) -> Frame:
    """모습 + 시각(초) → 화면 한 장. 같은 모습이라도 t에 따라 깜빡임·둘러보기가 바뀐다.

    battery(0~100%)가 있으면 오른쪽 위에 배터리 그림을 더한다.
    drive: 조종 중 눈을 옮길 양. recording: 왼쪽 위 녹화 ●. watched: 왼쪽 위 카메라 그림 +
    글자 "보호자가 보는 중" (카메라가 켜진 것을 사람이 알 수 있게, #199·#200).
    """
    shapes = _eyes(look.mood, t, drive)
    ko, en = look.ko, look.en
    if recording:
        shapes = shapes + rec_dot(t)
    elif watched:
        shapes = shapes + camera_icon()
        ko, en = WATCHED_LABEL
    if battery is not None:
        shapes = shapes + battery_shapes(battery, t)
    return Frame(tuple(shapes), ko, en)


class FaceModel:
    """MQTT로 받은 소식을 모아 두고, 지금 그릴 화면을 만든다.

    MQTT 콜백(다른 스레드)이 on_*()를 부르고, 화면 루프가 frame()을 부르므로 잠금을 쓴다.

    보여 줄 차례: 연결 끊김·차 꺼짐 → 건네기 "가져가 주세요" → 집는 중 → 차 상태(멈춘 까닭은
    REASON_SHOW_S 동안, 집 도착은 DOCKED_HAPPY_S 동안) → 쉬는 중인데 배터리가 낮으면 충전해 주세요.
    녹화 ●·보호자 카메라 그림은 어떤 표정 위에도 얹는다.
    """

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._battery: int | None = None
        self._battery_at = 0.0
        self._lock = threading.Lock()
        self._state: str | None = None
        self._state_at = 0.0  # 지금 상태를 받은 때 (집 도착·멈춘 까닭을 잠깐만 보이기)
        self._connected = False
        self._connected_at = 0.0  # MQTT에 붙은 때 (팔 소식을 한 번도 못 들었을 때 셈)
        self._arm_heard_at: float | None = None  # 팔 서비스 소식(arm/status)을 마지막으로 들은 때
        self._arm_usb: bool | None = None  # 팔 보드 USB가 꽂혀 있나 (None = 모름·못 봄)
        self._car_online: bool | None = None
        # 팔이 하는 일 (차 → 팔 명령으로 앎): "release"(건네기)·"grab"(집기) 또는 None
        self._arm_task: str | None = None
        self._arm_task_id: str | None = None
        self._arm_task_at = 0.0
        self._drive: tuple[float, float, float] = (0.0, 0.0, 0.0)  # 마지막 조이스틱 vx·vy·wz
        self._drive_at: float | None = None
        self._fall_at: float | None = None  # 마지막 낙상 신호를 들은 때
        self._camera_on = False  # 차가 손목 카메라를 켜 두었나 (빛 찾기 켜기는 빼고)
        self._camera_at = 0.0
        self._record_until: float | None = None  # 출동 영상 녹화로 보는 끝 시각
        # 일하던 중 잠깐 쉰 것을 가리기: 마지막으로 일하던 상태, 쉬기 시작한 때, 물어와 끝 시각
        self._busy_state: str | None = None
        self._idle_since: float | None = None
        self._fetch_until: float | None = None

    # ---------- 연결·상태 ----------

    def on_connected(self, connected: bool) -> None:
        with self._lock:
            if connected and not self._connected:
                self._connected_at = self._clock()
                self._arm_heard_at = None  # 끊긴 동안의 일은 모른다: 붙은 때부터 다시 센다
            self._connected = connected

    def on_arm_alive(self) -> None:
        """팔 서비스가 arm/status로 무엇이든(ready·working·done) 보냈다: 켜져 있다."""
        with self._lock:
            self._arm_heard_at = self._clock()

    def on_arm_usb(self, present: bool | None) -> None:
        """팔 보드 USB가 꽂혀 있나 (None = 볼 수 없음).
        뽑혀 있으면 팔 서비스가 ready를 보내도 꺼짐으로 본다."""
        with self._lock:
            self._arm_usb = present

    def _arm_off(self) -> bool:
        """잠금 안에서: 팔 보드가 뽑혔거나 팔 서비스 소식이 ARM_SILENT_S 넘게 없나."""
        if self._arm_usb is False:
            return True
        last = self._arm_heard_at if self._arm_heard_at is not None else self._connected_at
        return self._clock() - last > ARM_SILENT_S

    def arm_off(self) -> bool:
        with self._lock:
            return self._connected and self._arm_off()

    def on_state(self, state: str) -> None:
        with self._lock:
            now = self._clock()
            if state == "idle":
                if self._state != "idle":
                    self._idle_since = now  # 여기서부터 IDLE_HOLD_S 동안 앞 모습을 둔다
            elif state == DOCKED or state.startswith(REASON_PREFIX):
                self._end_task()  # 일이 끝났다 (집 도착·멈춘 까닭): 그대로 보인다
            else:
                self._busy_state = state
                self._idle_since = None
            self._state = state
            self._state_at = now

    def on_command(self, cmd: str) -> None:
        """폰(또는 차 쪽 도구) → 차 명령. 멈춤이면 쉬는 중을 바로 보이고, grab(물어와)이면
        끝날 때까지 쉬는 중을 가린다. drive는 on_drive가 맡는다."""
        with self._lock:
            if cmd == "stop":
                self._end_task()
            elif cmd == "grab":
                self._fetch_until = self._clock() + FETCH_MAX_S

    def _end_task(self) -> None:
        """잠금 안에서: 일하던 기억을 지운다 (멈춤·끝). 다음 idle은 바로 쉬는 중이다."""
        self._busy_state = None
        self._idle_since = None
        self._fetch_until = None

    def _hold_busy(self) -> bool:
        """잠금 안에서: 지금 온 idle을 가리고 앞 모습을 둘까."""
        if self._busy_state is None:
            return False
        now = self._clock()
        if self._arm_task is not None:
            return True  # 팔이 잡거나 건네는 중
        if self._fetch_until is not None:
            if now < self._fetch_until:
                return True  # 물어와 중
            self._fetch_until = None
        return self._idle_since is not None and now - self._idle_since < IDLE_HOLD_S

    def on_online(self, online: bool) -> None:
        with self._lock:
            self._car_online = online
            if not online:
                self._state = None  # 차가 꺼졌으면 마지막 상태는 지난 이야기다
                self._end_task()
                self._arm_task = None
                self._camera_on = False
                self._record_until = None

    # ---------- 팔 (건네기·집기) ----------

    def on_handover(self, cmd_id: str | None) -> None:
        """차가 팔에 release(건네기)를 보냈다 → 시간을 재기 시작한다."""
        self._start_arm_task("release", cmd_id)

    def on_grab(self, cmd_id: str | None) -> None:
        """차가 팔에 grab(집기)을 보냈다 → 팔이 끝낼 때까지 집는 중."""
        self._start_arm_task("grab", cmd_id)

    def _start_arm_task(self, task: str, cmd_id: str | None) -> None:
        with self._lock:
            self._arm_task = task
            self._arm_task_id = cmd_id
            self._arm_task_at = self._clock()
            if self._busy_state is None and task == "release":
                self._busy_state = "arrived"  # 건네기 10초 전까지 idle이 와도 "도착!"을 둔다

    def on_arm_done(self, cmd_id: str | None, result: str | None = None) -> None:
        """팔이 일을 끝냈다고 답했다. 하던 그 명령의 답이거나 건네기·집기 답이면 내린다.

        상황판이 몇 초마다 보내는 camera 켜기 같은 다른 명령의 done(id "dashboard")은 무시한다.
        """
        with self._lock:
            same = self._arm_task_id is not None and cmd_id == self._arm_task_id
            if same or result in HANDOVER_RESULTS or result in GRAB_RESULTS:
                self._arm_task = None
                self._idle_since = self._clock()  # 팔이 끝난 뒤에도 잠깐은 앞 모습
            if result in HANDOVER_RESULTS:
                self._fetch_until = None  # 건네기까지 끝: 물어와 끝

    def on_arm_stop(self) -> None:
        """팔에 멈춤이 갔다: 놓지 않고 멈추므로 "가져가 주세요"·"집는 중"을 내린다."""
        with self._lock:
            self._arm_task = None
            self._end_task()

    def _arm_look(self) -> Look | None:
        """팔이 하는 일의 모습 (잠금 안에서 부른다). 없거나 아직 때가 아니면 None."""
        if self._arm_task is None:
            return None
        elapsed = self._clock() - self._arm_task_at
        if self._arm_task == "release":
            if elapsed >= HANDOVER_MAX_S:
                self._arm_task = None  # 답을 놓쳤다: 내린다
                return None
            return HANDOVER if elapsed >= HANDOVER_ASK_AFTER_S else HANDOVER_WAIT
        if elapsed >= GRAB_MAX_S:
            self._arm_task = None
            return None
        return GRABBING

    # ---------- 조이스틱 ----------

    def on_drive(self, vx: float, vy: float, wz: float) -> None:
        """폰 조이스틱 drive (앞 +·왼쪽 +·왼쪽 돌기 +). 조종 중 눈이 이쪽으로 쏠린다."""
        with self._lock:
            self._drive = (vx, vy, wz)
            self._drive_at = self._clock()

    def _drive_offset(self) -> tuple[int, int]:
        """조종 중 눈을 옮길 양 (오른쪽 +, 아래 +). 오래됐으면 가운데."""
        if self._drive_at is None or self._clock() - self._drive_at > DRIVE_FRESH_S:
            return (0, 0)
        vx, vy, wz = self._drive
        dx = 0
        if vy > 0.02 or wz > 0.1:  # 왼쪽으로 가거나 돈다
            dx = -DRIVE_EYE_DX
        elif vy < -0.02 or wz < -0.1:
            dx = DRIVE_EYE_DX
        dy = -DRIVE_EYE_DY if vx > 0.02 else (DRIVE_EYE_DY if vx < -0.02 else 0)
        return (dx, dy)

    # ---------- 손목 카메라 (녹화·보호자 실시간) ----------

    def on_fall(self) -> None:
        """폰 → 차 낙상 신호. 곧 손목 카메라가 켜지면 출동 영상 녹화다 (#199)."""
        with self._lock:
            self._fall_at = self._clock()

    def on_camera(self, on: bool) -> None:
        """차가 손목 카메라를 켰다·껐다 (빛 찾기의 어두운 노출 켜기는 부르지 않는다)."""
        with self._lock:
            now = self._clock()
            if not on:
                self._camera_on = False
                self._record_until = None
                return
            just_fell = self._fall_at is not None and now - self._fall_at <= RECORD_AFTER_FALL_S
            if just_fell and self._record_until is None:
                self._record_until = self._fall_at + RECORD_MAX_S
            if not self._camera_on:
                self._camera_at = now
            self._camera_on = True

    def _camera_marks(self) -> tuple[bool, bool]:
        """(녹화 중, 보호자 보는 중). 녹화가 끝났는데 카메라가 켜져 있으면 보호자가 보는 중이다."""
        if not self._camera_on:
            return (False, False)
        now = self._clock()
        if self._record_until is not None:
            if now < self._record_until:
                return (True, False)
            self._record_until = None
            self._camera_at = now  # 여기서부터 보호자가 보는 시간
        if now - self._camera_at > WATCH_MAX_S:
            self._camera_on = False  # 끄기를 놓쳤다: 지운다
            return (False, False)
        return (False, True)

    # ---------- 배터리 ----------

    def on_battery(self, percent: int) -> None:
        with self._lock:
            self._battery = percent
            self._battery_at = self._clock()

    def _battery_now(self) -> int | None:
        if self._battery is None or not self._connected:
            return None
        if self._clock() - self._battery_at > BATTERY_STALE_S:
            return None
        return self._battery

    def battery(self) -> int | None:
        """지금 보여 줄 배터리 %. 받은 적 없거나 오래됐거나 MQTT가 끊겼으면 None."""
        with self._lock:
            return self._battery_now()

    # ---------- 화면 ----------

    def _look(self) -> Look:
        """잠금 안에서: 지금 보여 줄 모습."""
        if not self._connected or self._car_online is False:
            return look_for(self._state, self._connected, self._car_online)  # 연결 문제가 먼저
        arm = self._arm_look()
        if arm is not None:
            return arm
        state = self._state
        elapsed = self._clock() - self._state_at
        if state == "idle" and self._hold_busy():
            state = self._busy_state  # 일하던 중 잠깐 쉼: 앞 모습 그대로
        if state == DOCKED:  # 집 도착: 잠깐 "도착!", 그다음 쉬는 중
            state = "arrived" if elapsed < DOCKED_HAPPY_S else "idle"
        elif state == DRIVING_STATE:
            return DRIVING
        elif state == HOME_STATE:
            return GOING_HOME
        elif state is not None and state.startswith(REASON_PREFIX):
            reason = state[len(REASON_PREFIX) :]
            if elapsed < REASON_SHOW_S and reason in REASON_LOOKS:
                return REASON_LOOKS[reason]
            state = "idle"  # 까닭은 잠깐만, 그다음 쉬는 중
        look = look_for(state, self._connected, self._car_online)
        battery = self._battery_now()
        if look is STATE_LOOKS["idle"] and battery is not None and battery <= BATTERY_CHARGE:
            return CHARGE
        if (look is STATE_LOOKS["idle"] or look is WAITING) and self._arm_off():
            return ARM_OFF  # 쉬는 중에만: 일하는 중 표정은 가리지 않는다
        return look

    def look(self) -> Look:
        with self._lock:
            return self._look()

    def frame(self, t: float) -> Frame:
        with self._lock:
            look = self._look()
            recording, watched = self._camera_marks()
            drive = self._drive_offset() if look is DRIVING else (0, 0)
            battery = self._battery_now()
        return make_frame(look, t, battery, drive=drive, recording=recording, watched=watched)
