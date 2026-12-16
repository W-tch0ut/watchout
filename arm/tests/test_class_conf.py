"""물체별 기준선 시험 — 진짜 AI 모델 대신 정해 둔 결과를 돌려주는 가짜 모델을 씀.

.venv\\Scripts\\python.exe -m pytest tests/test_class_conf.py -q
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from vision.detector import Detector, class_conf  # noqa: E402

NAMES = ["cup", "glasses", "phone", "remote"]


class FakeModel:
    """predict 할 때 받은 기준선을 기억하고, 정해 둔 상자들을 돌려줌 (기준선보다 낮은 건 빼고 — 진짜처럼)"""

    names = dict(enumerate(NAMES))

    def __init__(self, hits):
        self.hits = hits  # [(물체 번호, 확신도)]
        self.asked = None

    def predict(self, frame, conf, imgsz, verbose):
        self.asked = conf
        keep = [(c, s) for c, s in self.hits if s >= conf]
        boxes = SimpleNamespace(
            xyxy=SimpleNamespace(tolist=lambda: [[10, 10, 50, 50]] * len(keep)),
            cls=SimpleNamespace(tolist=lambda: [float(c) for c, _ in keep]),
            conf=SimpleNamespace(tolist=lambda: [s for _, s in keep]),
        )
        return [SimpleNamespace(boxes=boxes, names=self.names)]


def detector(hits, conf=None):
    d = Detector.__new__(Detector)  # 진짜 모델 불러오기(__init__) 없이
    d.model = FakeModel(hits)
    d.names = NAMES
    d.conf = conf or config.CONFIDENCE
    d.imgsz = 640
    d.class_conf = class_conf(NAMES) if conf is None else {}
    return d


def found(d):
    return sorted((f["name"], f["conf"]) for f in d.detect(np.zeros((640, 480, 3), np.uint8)))


def test_each_object_uses_its_own_line():
    # 휴대폰 0.65 는 휴대폰 기준(0.70)보다 낮아서 빠짐, 리모컨 0.30 은 리모컨 기준(0.25)보다 높아서 남음
    d = detector([(2, 0.65), (3, 0.30), (0, 0.50), (1, 0.55)])
    assert found(d) == [("cup", 0.5), ("remote", 0.3)]
    assert d.model.asked == min(
        config.CONFIDENCE, *config.CLASS_CONFIDENCE.values()
    )  # 가장 낮은 값으로 찾음


def test_object_without_own_line_uses_common_line():
    # 컵은 따로 정한 값이 없음 → 공통 기준선 0.45
    assert "cup" not in config.CLASS_CONFIDENCE
    assert found(detector([(0, 0.44)])) == []
    assert found(detector([(0, 0.46)])) == [("cup", 0.46)]


def test_given_conf_turns_off_object_lines():
    # 관제 화면처럼 기준선을 직접 주면(0.10) 물체별 값은 안 씀 → 슬라이더로 거름
    d = detector([(2, 0.15)], conf=0.10)
    assert found(d) == [("phone", 0.15)]


def test_base_model_is_not_affected():
    # 사람 감지용 기본 모델(80가지)에는 적용 안 함 (cup · remote 같은 이름이 있어도)
    assert class_conf(["person", "cup", "remote", "cell phone"]) == {}


def test_hailo_table_is_separate():
    """Hailo 칩용 표는 따로 — hailo=True 면 HAILO_CLASS_CONFIDENCE, 사람 모델엔 여전히 미적용"""
    import config
    from vision.detector import class_conf

    names = ["cup", "glasses", "phone", "remote", "teddy"]  # 12/14 모델부터 5가지
    assert class_conf(names, hailo=True) == config.HAILO_CLASS_CONFIDENCE
    assert (
        class_conf(names, hailo=True)["teddy"] == 0.50
        and class_conf(names, hailo=True)["cup"] == 0.60
    )
    assert class_conf(names) == config.CLASS_CONFIDENCE
    assert class_conf(["person", "cup"], hailo=True) == {}
