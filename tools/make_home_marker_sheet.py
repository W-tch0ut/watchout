"""A4 한 장짜리 하우스(집) 마커 인쇄물을 만든다 (하우스 복귀).

- 마커: ArUco DICT_4X4_50, id 0, 검은 사각형 한 변 정확히 8cm (car/home_marker.py 기본값과 같다).
- 종이 아래 가장자리를 바닥에 닿게 붙이면 마커 가운데가 바닥에서 9.3cm(차 렌즈 높이)에 온다.
- 맨 위 8cm 자로 인쇄 크기를 확인한다. 만든 뒤 그림에서 마커를 다시 찾아 크기·높이를 출력한다.

PC에서 (OpenCV는 demo/requirements.txt, Pillow는 따로 설치):

    python -m tools.make_home_marker_sheet docs/home/home-marker-a4.pdf
"""

from __future__ import annotations

import argparse

DPI = 300
PX_PER_CM = DPI / 2.54
A4_W_CM, A4_H_CM = 21.0, 29.7
MARKER_CM = 8.0
CENTER_FROM_BOTTOM_CM = 9.3  # 차 렌즈 높이 (CLAUDE.md 로봇카 판단 기준값)
FONT = "C:/Windows/Fonts/malgun.ttf"
FONT_BOLD = "C:/Windows/Fonts/malgunbd.ttf"
GRAY = 150


def cm(value: float) -> int:
    return round(value * PX_PER_CM)


def make_sheet(pdf_path: str, preview_path: str | None = None) -> tuple[float, float]:
    """PDF를 만들고, 다시 찾은 마커의 (한 변 cm, 가운데 높이 cm)를 돌려준다."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    width, height = cm(A4_W_CM), cm(A4_H_CM)

    def from_bottom(value_cm: float) -> int:
        return height - cm(value_cm)

    page = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(page)

    # 마커: 6x6 칸(테두리 포함)을 칸 경계가 흐려지지 않게 키운다
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    cells = cv2.aruco.generateImageMarker(dictionary, 0, 6)
    side = cm(MARKER_CM)
    marker = cv2.resize(cells, (side, side), interpolation=cv2.INTER_NEAREST)
    cx, cy = width // 2, from_bottom(CENTER_FROM_BOTTOM_CM)
    x0, y0 = cx - side // 2, cy - side // 2
    page.paste(Image.fromarray(marker), (x0, y0))

    # 집 그림: 마커에서 2cm 넘게 떨어진 얇은 회색 선 (마커 찾기를 방해하지 않게)
    wall_l, wall_r = cm(3.0), width - cm(3.0)
    wall_top, floor = from_bottom(18.5), from_bottom(0.8)
    peak = (width // 2, from_bottom(25.0))
    for line in (
        [(wall_l, floor), (wall_l, wall_top)],
        [(wall_r, floor), (wall_r, wall_top)],
        [(wall_l - cm(1.2), wall_top + cm(1.0)), peak],
        [(wall_r + cm(1.2), wall_top + cm(1.0)), peak],
        [(wall_l - cm(1.0), floor), (wall_r + cm(1.0), floor)],
    ):
        draw.line(line, fill=GRAY, width=6)

    title = ImageFont.truetype(FONT_BOLD, 70)
    body = ImageFont.truetype(FONT, 38)
    small = ImageFont.truetype(FONT, 30)
    draw.text((cx, from_bottom(21.0)), "WatchOut 하우스", font=title, fill=60, anchor="mm")

    # 크기 확인 자
    ruler_y = cm(2.0)
    rx0, rx1 = cx - cm(MARKER_CM / 2), cx + cm(MARKER_CM / 2)
    draw.line([(rx0, ruler_y), (rx1, ruler_y)], fill=0, width=5)
    for x in (rx0, rx1):
        draw.line([(x, ruler_y - cm(0.3)), (x, ruler_y + cm(0.3))], fill=0, width=5)
    notes = ("이 선이 자로 8cm면 크기가 맞아요", "인쇄: 실제 크기(100%) · '용지에 맞춤' 끄기")
    for i, text in enumerate(notes):
        draw.text((cx, ruler_y + cm(0.8 + 0.8 * i)), text, font=body, fill=0, anchor="mm")

    # 높이 표시
    mx = wall_r - cm(1.2)
    draw.line([(mx, cy), (mx, height - cm(0.1))], fill=GRAY, width=3)
    draw.line([(x0 + side + cm(0.4), cy), (mx + cm(0.3), cy)], fill=GRAY, width=3)
    draw.text((mx - cm(0.3), cy + cm(2.5)), "9.3cm", font=small, fill=GRAY, anchor="rm")

    tips = (
        "아래 가장자리를 바닥에 닿게 벽에 붙이세요 (마커 가운데 = 바닥에서 9.3cm)",
        "흰 여백을 자르지 마세요 · 구기거나 접지 말고 평평하게 · ArUco 4x4_50 id 0, 8cm",
    )
    for i, text in enumerate(tips):
        draw.text((cx, from_bottom(2.8 - 0.8 * i)), text, font=small, fill=90, anchor="mm")

    page.save(pdf_path, "PDF", resolution=DPI)
    if preview_path:
        page.convert("RGB").resize((width // 4, height // 4)).save(preview_path)

    # 스스로 확인: 만든 그림에서 마커를 다시 찾는다
    detector = cv2.aruco.ArucoDetector(dictionary, cv2.aruco.DetectorParameters())
    corners, ids, _ = detector.detectMarkers(np.array(page))
    if ids is None or ids.reshape(-1).tolist() != [0]:
        raise RuntimeError("marker not found in the sheet")
    found = corners[0].reshape(4, 2)
    side_cm = float(np.linalg.norm(found[1] - found[0])) / PX_PER_CM
    center_cm = (height - float(found[:, 1].mean())) / PX_PER_CM
    return side_cm, center_cm


def main() -> None:
    p = argparse.ArgumentParser(description="A4 하우스 마커 인쇄물 만들기")
    p.add_argument("pdf", help="저장할 PDF")
    p.add_argument("--preview", help="미리보기 PNG (선택)")
    args = p.parse_args()
    side_cm, center_cm = make_sheet(args.pdf, args.preview)
    print(f"saved {args.pdf}: marker {side_cm:.2f}cm, center {center_cm:.2f}cm above the floor")


if __name__ == "__main__":
    main()
