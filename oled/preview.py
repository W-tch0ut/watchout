"""PC에서 OLED 표정을 그림 파일로 미리 본다 (기기 없이). Pillow가 필요하다.

    python -m oled.preview --out oled_preview.png [--battery 64]

상태마다 화면 한 장씩, 실제 OLED와 같은 함수(oled.draw.draw_frame)로 그려 한 장에 모은다.
그림 파일은 커밋하지 않는다.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from oled.draw import draw_frame, find_font, load_font
from oled.face import (
    ARM_OFF,
    CAR_OFF,
    CHARGE,
    DRIVING,
    GOING_HOME,
    HANDOVER,
    HANDOVER_WAIT,
    HEIGHT,
    NO_BROKER,
    REASON_LOOKS,
    STATE_LOOKS,
    WAITING,
    WIDTH,
    make_frame,
)

GAP = 4  # 화면 사이 간격 (점)
COLUMNS = 4
SCALE = 3  # 작은 화면을 보기 좋게 키우는 배율


def preview_looks():
    """(이름, 모습) 목록: 차 상태 전부 + 연결 상태 + OLED만의 모습 (#308)."""
    looks = list(STATE_LOOKS.items())
    looks += [("(waiting)", WAITING), ("(no mqtt)", NO_BROKER), ("(car off)", CAR_OFF)]
    looks += [("(handover wait)", HANDOVER_WAIT), ("(handover)", HANDOVER)]  # 건네기
    looks += [("(going home)", GOING_HOME), ("(driving)", DRIVING), ("(charge)", CHARGE)]
    looks += [("(arm off)", ARM_OFF)]  # 팔 서비스 소식이 끊김
    looks += [(f"(reason {name})", look) for name, look in REASON_LOOKS.items()]
    return looks


def render_sheet(t: float = 1.0, battery: int | None = None):
    from PIL import Image, ImageDraw

    font, has_korean = load_font(find_font())
    looks = preview_looks()
    rows = (len(looks) + COLUMNS - 1) // COLUMNS
    sheet = Image.new("L", (COLUMNS * (WIDTH + GAP), rows * (HEIGHT + GAP)), 90)
    for i, (_, look) in enumerate(looks):
        screen = Image.new("1", (WIDTH, HEIGHT), 0)
        draw_frame(ImageDraw.Draw(screen), make_frame(look, t, battery), font, has_korean)
        x, y = (i % COLUMNS) * (WIDTH + GAP), (i // COLUMNS) * (HEIGHT + GAP)
        sheet.paste(screen.convert("L"), (x, y))
    return sheet.resize((sheet.width * SCALE, sheet.height * SCALE), Image.NEAREST)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="OLED 표정 미리보기 그림 만들기")
    p.add_argument("--out", type=Path, default=Path("oled_preview.png"))
    p.add_argument("--t", type=float, default=1.0, help="시각(초): 깜빡임·둘러보기 모습이 바뀐다")
    p.add_argument("--battery", type=int, default=None, help="오른쪽 위 배터리 %%(0~100)")
    args = p.parse_args(argv)
    render_sheet(args.t, args.battery).save(args.out)
    print(f"저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
