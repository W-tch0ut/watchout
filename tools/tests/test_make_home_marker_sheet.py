"""A4 하우스 마커 인쇄물 테스트. OpenCV·Pillow·맑은 고딕이 있는 PC에서만 돈다 (CI에서는 건너뜀)."""

import os

import pytest

from tools.make_home_marker_sheet import (
    CENTER_FROM_BOTTOM_CM,
    FONT,
    MARKER_CM,
    make_sheet,
    print_scaling,
)

pytest.importorskip("cv2")
pytest.importorskip("PIL")
if not os.path.exists(FONT):
    pytest.skip("Malgun Gothic font not found", allow_module_level=True)


def test_sheet_has_17cm_marker_near_the_floor(tmp_path):
    side_cm, center_cm = make_sheet(str(tmp_path / "sheet.pdf"))
    assert side_cm == pytest.approx(MARKER_CM, abs=0.05)
    assert center_cm == pytest.approx(CENTER_FROM_BOTTOM_CM, abs=0.05)
    assert (tmp_path / "sheet.pdf").stat().st_size > 0


def test_pdf_asks_printer_for_actual_size(tmp_path):
    """남에게 인쇄를 부탁해도 '용지에 맞춤'으로 줄지 않게 PDF가 실제 크기를 요청한다."""
    path = tmp_path / "sheet.pdf"
    make_sheet(str(path))
    assert print_scaling(str(path)) == "None"
