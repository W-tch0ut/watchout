"""owner_view 테스트: 사람 네모·빛 원이 그려지고 원본은 그대로인지 (가짜 검은 사진)."""

import numpy as np
import pytest

from car.owner_view import BEACON_COLOR, PERSON_COLOR, BeaconMark, draw_owner_view

H, W = 480, 640


def color_pixels(img, bgr):
    return int(np.all(img == np.array(bgr, np.uint8), axis=2).sum())


def test_draws_person_box_and_beacon_without_touching_original():
    pytest.importorskip("cv2")  # CI 3.10에는 OpenCV가 없다. 차 컨테이너·PC에서 돈다
    src = np.zeros((H, W, 3), np.uint8)
    out = draw_owner_view(
        src, [(100, 100, 200, 400)], BeaconMark(300, 200, 2.0, 9.0, 150.0), "scan pan +60"
    )

    assert not src.any()  # 원본은 그대로
    assert out.shape == src.shape
    assert color_pixels(out[95:106, 95:206], PERSON_COLOR) > 0  # 네모 위쪽 선
    assert color_pixels(out[170:231, 270:331], BEACON_COLOR) > 0  # 빛 원
    assert not out[300:310, 120:180].any()  # 네모 안은 비어 있다


def test_no_beacon_draws_only_people_and_text():
    pytest.importorskip("cv2")
    out = draw_owner_view(np.zeros((H, W, 3), np.uint8), [], None, "no light")
    assert color_pixels(out, BEACON_COLOR) == 0
    assert color_pixels(out, PERSON_COLOR) == 0
    assert out[:40].any()  # 상태 글자
