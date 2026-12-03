"""A4 하우스 마커 인쇄물 테스트. OpenCV·Pillow·맑은 고딕이 있는 PC에서만 돈다 (CI에서는 건너뜀)."""

import os

import pytest

from tools.make_home_marker_sheet import CENTER_FROM_BOTTOM_CM, FONT, MARKER_CM, make_sheet

pytest.importorskip("cv2")
pytest.importorskip("PIL")
if not os.path.exists(FONT):
    pytest.skip("Malgun Gothic font not found", allow_module_level=True)


def test_sheet_has_8cm_marker_at_lens_height(tmp_path):
    side_cm, center_cm = make_sheet(str(tmp_path / "sheet.pdf"))
    assert side_cm == pytest.approx(MARKER_CM, abs=0.05)
    assert center_cm == pytest.approx(CENTER_FROM_BOTTOM_CM, abs=0.05)
    assert (tmp_path / "sheet.pdf").stat().st_size > 0
