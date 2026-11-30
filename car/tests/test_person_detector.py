"""person_detector 테스트. 헤일로 없이 NMS 결과 모양의 가짜 배열로 해석 부분만 확인한다."""

import numpy as np
import pytest

from car.person_detector import HailoPersonDetector, Letterbox, PersonBox, parse_person_boxes

IMG_W, IMG_H = 640, 480
LETTERBOX = Letterbox.fit(IMG_W, IMG_H, 640, 640)  # scale 1.0, 아래쪽 160줄은 빈 칸


def nms(person_rows, other_rows=()):
    """클래스별 [y0, x0, y1, x1, score] 목록. 0번이 사람."""
    return [np.array(person_rows, dtype=np.float32), np.array(other_rows, dtype=np.float32)]


def test_letterbox_keeps_aspect_ratio():
    box = Letterbox.fit(640, 480, 640, 640)
    small = Letterbox.fit(1280, 960, 640, 640)

    assert box.scale == pytest.approx(1.0)
    assert small.scale == pytest.approx(0.5)


def test_person_box_is_converted_to_image_pixels():
    # 모델 입력(640x640) 비율 좌표 → 원래 사진 픽셀
    rows = [[0.0, 0.45, 0.33, 0.57, 0.89]]

    boxes = parse_person_boxes(nms(rows), LETTERBOX, IMG_W, IMG_H)

    assert len(boxes) == 1
    box = boxes[0]
    assert (box.x0, box.y0, box.x1) == pytest.approx((288.0, 0.0, 364.8))
    assert box.y1 == pytest.approx(0.33 * 640)
    assert box.score == pytest.approx(0.89)


def test_low_score_boxes_are_dropped():
    rows = [[0.1, 0.1, 0.5, 0.3, 0.9], [0.4, 0.5, 0.7, 0.6, 0.14]]  # 두 번째는 바닥 반사 같은 것

    boxes = parse_person_boxes(nms(rows), LETTERBOX, IMG_W, IMG_H, min_score=0.5)

    assert [b.score for b in boxes] == pytest.approx([0.9])


def test_other_classes_are_ignored():
    boxes = parse_person_boxes(nms([], [[0.1, 0.1, 0.5, 0.5, 0.99]]), LETTERBOX, IMG_W, IMG_H)

    assert boxes == []


def test_box_is_clipped_to_image():
    # 아래쪽 빈 칸까지 내려간 상자는 사진 높이(480)로 자른다
    boxes = parse_person_boxes(nms([[0.5, 0.1, 0.9, 0.2, 0.8]]), LETTERBOX, IMG_W, IMG_H)

    assert boxes[0].y1 == IMG_H


def test_empty_output_gives_no_boxes():
    assert parse_person_boxes([], LETTERBOX, IMG_W, IMG_H) == []


def test_person_box_geometry():
    box = PersonBox(x0=100, y0=50, x1=140, y1=250, score=0.9)

    assert box.center_x == 120
    assert box.width == 40
    assert box.height == 200


def test_hailo_detector_must_be_opened_before_detect():
    with pytest.raises(RuntimeError):
        HailoPersonDetector().detect(np.zeros((IMG_H, IMG_W, 3), dtype=np.uint8))
