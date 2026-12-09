"""출동 영상 날짜·시간 찍기 테스트 (#199). 작은 가짜 화면만 쓴다."""

import numpy as np
import pytest

from car.video_stamp import format_stamp, stamp_time

# 2026-12-08 05:32:39 UTC = 한국 시간 14:32:39
EPOCH_S = 1796707959  # 차 컨테이너는 Python 3.10이라 datetime.UTC 없이 숫자로 둔다


def gray_frame(width: int, height: int) -> np.ndarray:
    return np.full((height, width, 3), 128, dtype=np.uint8)


def test_format_stamp_uses_korean_time_not_the_container_utc_clock():
    assert format_stamp(EPOCH_S) == "2026-12-08 14:32:39"


def test_format_stamp_rolls_over_to_the_next_day_in_korea():
    late_utc = 1796745600  # 2026-12-08 16:00:00 UTC
    assert format_stamp(late_utc) == "2026-12-09 01:00:00"


@pytest.mark.parametrize(("width", "height"), [(640, 480), (320, 240)])
def test_stamp_draws_white_text_in_the_bottom_left_only(width, height):
    pytest.importorskip("cv2")  # CI에는 OpenCV가 없다. 차 컨테이너에서 돌린다
    frame = gray_frame(width, height)
    out = stamp_time(frame, EPOCH_S)

    assert out is frame
    changed = np.any(frame != 128, axis=2)
    rows, cols = np.nonzero(changed)
    assert rows.size > 0
    assert rows.min() > height * 0.8  # 아래쪽에만
    assert cols.max() < width * 0.75  # 왼쪽부터, 오른쪽 끝까지 가지 않음
    assert np.any(np.all(frame > 230, axis=2))  # 흰 글씨 (가장자리는 부드럽게 섞임)
    assert np.any(np.all(frame < 30, axis=2))  # 검은 테두리


@pytest.mark.parametrize(("width", "height"), [(640, 480), (320, 240)])
def test_stamp_outline_keeps_text_readable_on_a_white_floor(width, height):
    # 흰 글씨만 찍히면 밝은 바닥에서 안 보인다. 검은 테두리가 꼭 남아야 한다 (#221)
    pytest.importorskip("cv2")
    frame = np.full((height, width, 3), 255, dtype=np.uint8)
    stamp_time(frame, EPOCH_S)
    assert np.count_nonzero(np.all(frame < 30, axis=2)) > 100


def test_stamp_rejects_a_gray_image():
    with pytest.raises(ValueError):
        stamp_time(np.zeros((240, 320), dtype=np.uint8), EPOCH_S)
