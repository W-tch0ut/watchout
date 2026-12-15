"""화면 한 장(Frame)을 Pillow ImageDraw에 그린다.

실제 OLED(oled/display.py)와 PC 미리보기(oled/preview.py)가 같은 함수를 쓴다.
그래서 PC에서 그림 파일로 본 모습이 OLED에도 그대로 나온다.
Pillow는 이 모듈 안에서 직접 import하지 않는다 (글꼴 찾기만 필요할 때 불러온다).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from oled.face import FACE_HEIGHT, HEIGHT, WIDTH, Frame, Shape

# 한글 글꼴 후보 (라즈베리파이: sudo apt install fonts-nanum). 앞에서부터 처음 있는 것을 쓴다.
KOREAN_FONTS = (
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/malgun.ttf",  # PC 미리보기용 (Windows 맑은 고딕)
)
FONT_SIZE = 13
LABEL_CENTER = (WIDTH // 2, (FACE_HEIGHT + HEIGHT) // 2)  # 상태 글자 가운데 (64, 56)


def find_font(
    candidates: Iterable[str] = KOREAN_FONTS, exists: Callable[[str], bool] | None = None
) -> str | None:
    """후보 중 처음으로 있는 글꼴 경로. 없으면 None (그때는 영어 글자를 쓴다)."""
    check = exists or (lambda p: Path(p).is_file())
    for path in candidates:
        if check(path):
            return path
    return None


def load_font(path: str | None):
    """(글꼴, 한글 가능 여부). 한글 글꼴이 없으면 Pillow 기본 글꼴(영어만)."""
    from PIL import ImageFont

    if path is not None:
        try:
            return ImageFont.truetype(path, FONT_SIZE), True
        except OSError:
            pass
    return ImageFont.load_default(), False


def _fill(color: int) -> str:
    return "white" if color else "black"


def draw_shape(draw, shape: Shape) -> None:
    color = _fill(shape.color)
    if shape.kind == "line":
        draw.line(shape.xy, fill=color, width=shape.width, joint="curve")
    elif shape.kind == "ellipse":
        fill = color if shape.filled else None
        draw.ellipse(shape.xy, fill=fill, outline=color, width=shape.width)
    elif shape.kind == "polygon":
        draw.polygon(shape.xy, fill=color)
    elif shape.kind == "rect":
        fill = color if shape.filled else None
        draw.rectangle(shape.xy, fill=fill, outline=color, width=shape.width)


def draw_frame(draw, frame: Frame, font, has_korean: bool) -> None:
    """눈 도형들을 그리고 아래 16줄 가운데에 상태 글자를 쓴다.

    anchor="mm": 글자의 가로·세로 가운데를 LABEL_CENTER에 맞춘다. 글꼴마다 윗여백이 달라도
    아래로 잘리지 않는다.
    """
    for shape in frame.shapes:
        draw_shape(draw, shape)
    text = frame.label(has_korean)
    draw.text(LABEL_CENTER, text, font=font, fill="white", anchor="mm")
