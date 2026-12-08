"""A4 한 장을 꽉 채우는 하우스(집) 마커 인쇄물(PDF)을 만든다 (하우스 복귀, car/home_marker.py).

- 마커: ArUco DICT_4X4_50, id 0, 검은 사각형 한 변 정확히 17cm (car/home_marker.py 기본값과 같다).
  A4 폭(21cm)에 양옆 흰 여백 2cm씩. 8cm였을 때는 약 1.5m까지만 읽혀서, 4m × 4m 방
  어디서든 보이게 키웠다 (가상 카메라 시험: 17cm는 약 3~4m).
- 종이 아래 가장자리를 바닥에 닿게 붙이면 마커 가운데가 바닥에서 10.5cm에 온다
  (렌즈 높이 9.3cm와 조금 달라도 된다: 위치 계산은 높이와 상관없다).
- 인쇄를 남에게 부탁해도 크기가 틀리지 않게:
  - PDF에 "실제 크기로 인쇄"(ViewerPreferences /PrintScaling /None)를 넣어, 인쇄 창이
    '용지에 맞춤'(보통 94~97%로 줄임) 대신 100%로 열리게 한다.
  - 맨 위에 카드 크기(85.6 × 54.0mm, 교통·체크카드·신분증 모두 같음) 칸을 그린다.
    자가 없어도 카드를 올려 딱 맞으면 크기가 맞다 (97%로 줄면 가로가 2.6mm 모자라 보인다).
- 만든 뒤 그림에서 마커를 다시 찾아 크기·높이를 출력한다.

PC에서 (OpenCV는 demo/requirements.txt, Pillow는 따로 설치):

    python -m tools.make_home_marker_sheet docs/home/home-marker-a4.pdf
"""

from __future__ import annotations

import argparse

# ── 설정 (종이·마커 크기) ──────────────────────────────

DPI = 300
PX_PER_CM = DPI / 2.54
A4_W_CM, A4_H_CM = 21.0, 29.7
MARKER_CM = 17.0
MARGIN_CM = 2.0  # 마커 둘레 흰 여백 (검은 테두리가 벽과 섞이지 않게)
CENTER_FROM_BOTTOM_CM = MARGIN_CM + MARKER_CM / 2  # 10.5cm
CARD_W_CM, CARD_H_CM = 8.56, 5.40  # ISO/IEC 7810 ID-1 (교통·체크카드, 신분증)
FONT = "C:/Windows/Fonts/malgun.ttf"
FONT_BOLD = "C:/Windows/Fonts/malgunbd.ttf"


# ── 인쇄물 만들기 ─────────────────────────────────────


def cm(value: float) -> int:
    """cm → 300dpi 픽셀."""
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

    title = ImageFont.truetype(FONT_BOLD, 60)
    body = ImageFont.truetype(FONT, 38)
    small = ImageFont.truetype(FONT, 30)
    draw.text((cx, cm(1.2)), "WatchOut 하우스 마커", font=title, fill=60, anchor="mm")

    # 크기 확인 칸 (카드 크기, 선 안쪽 가장자리가 정확히 카드 크기)
    line = 4
    bx0, by0 = cx - cm(CARD_W_CM / 2), cm(2.0)
    bx1, by1 = bx0 + cm(CARD_W_CM), by0 + cm(CARD_H_CM)
    draw.rectangle([bx0 - line, by0 - line, bx1 + line - 1, by1 + line - 1], outline=0, width=line)
    inside = ("카드(교통·체크카드)를", "이 칸에 올려 보세요", "딱 맞으면 크기 OK")
    for i, text in enumerate(inside):
        draw.text((cx, by0 + cm(1.7 + 1.0 * i)), text, font=body, fill=0, anchor="mm")

    notes = (
        "인쇄: 실제 크기(100%) · '용지에 맞춤' 끄기 · 카드보다 작으면 다시 인쇄",
        "이 글자가 위로, 종이 아래 가장자리를 바닥에 닿게 벽에 평평하게 붙이세요",
        f"흰 여백을 자르지 마세요 · 광택 없는 종이 · 검은 사각형 {MARKER_CM:g}cm (ArUco 4x4 id 0)",
    )
    for i, text in enumerate(notes):
        draw.text((cx, by1 + cm(0.8 + 0.75 * i)), text, font=small, fill=60, anchor="mm")

    page.save(pdf_path, "PDF", resolution=DPI)
    _ask_actual_size(pdf_path)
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


# ── PDF 인쇄 크기 설정 ────────────────────────────────


def _ask_actual_size(pdf_path: str) -> None:
    """PDF 인쇄 창이 '실제 크기'로 열리게 한다 (/ViewerPreferences /PrintScaling /None)."""
    from PIL import PdfParser

    pdf = PdfParser.PdfParser(pdf_path, mode="r+b")
    try:
        pdf.start_writing()
        pdf.write_obj(
            pdf.root_ref,
            Type=PdfParser.PdfName(b"Catalog"),
            Pages=pdf.pages_ref,
            ViewerPreferences=PdfParser.PdfDict(PrintScaling=PdfParser.PdfName(b"None")),
        )
        pdf.write_xref_and_trailer()
    finally:
        pdf.close()


def print_scaling(pdf_path: str) -> str | None:
    """PDF에 적힌 인쇄 크기 설정 ("None"이면 실제 크기). 없으면 None."""
    from PIL import PdfParser

    pdf = PdfParser.PdfParser(pdf_path)
    try:
        prefs = pdf.root.get(b"ViewerPreferences")
        if not prefs:
            return None
        value = prefs.get(b"PrintScaling")
        return None if value is None else bytes(value.name).decode()
    finally:
        pdf.close()


# ── 실행 ──────────────────────────────────────────────


def main() -> None:
    p = argparse.ArgumentParser(description="A4 하우스 마커 인쇄물 만들기")
    p.add_argument("pdf", help="저장할 PDF")
    p.add_argument("--preview", help="미리보기 PNG (선택)")
    args = p.parse_args()
    side_cm, center_cm = make_sheet(args.pdf, args.preview)
    print(f"saved {args.pdf}: marker {side_cm:.2f}cm, center {center_cm:.2f}cm above the floor")


if __name__ == "__main__":
    main()
