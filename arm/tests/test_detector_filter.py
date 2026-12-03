"""인식기 합치기 시험 — 진짜 YOLO 대신 정해진 이름만 돌려주는 가짜 인식기를 씀.

기본 모델(80가지를 앎)에서는 '사람' 만 남고, 내 모델 결과는 전부 남는지 본다.
(실물 카메라에서 기본 모델의 cell phone · suitcase · cup 상자가 섞여 나오던 문제, 2026-12-02)

.venv\\Scripts\\python.exe -m pytest tests/test_detector_filter.py -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision import classes  # noqa: E402
from vision.detector import MultiDetector  # noqa: E402


class FakeDetector:
    """detect() 를 부르면 정해 둔 이름들을 상자 결과처럼 돌려주는 가짜 인식기"""

    def __init__(self, names, found):
        self.names, self.found = names, found

    def detect(self, frame):
        return [{"name": n, "conf": 0.9} for n in self.found]


BASE = ["person", "cell phone", "cup", "suitcase", "toilet"]  # 기본 모델이 아는 이름 일부
MINE = ["cup", "glasses", "phone", "remote"]  # 내 모델


def test_base_model_keeps_only_person():
    base = FakeDetector(BASE, ["person", "cell phone", "cup", "suitcase"])
    mine = FakeDetector(MINE, ["phone", "remote"])
    found = [f["name"] for f in MultiDetector([base, mine]).detect(None)]
    assert found == ["person", "phone", "remote"]  # 기본 모델의 cell phone · cup · suitcase 는 빠짐


def test_my_cup_is_kept_but_base_cup_is_not():
    base = FakeDetector(BASE, ["cup"])  # 기본 모델의 cup → 팔이 엉뚱한 것을 집지 않게 버림
    mine = FakeDetector(MINE, ["cup"])  # 내 모델의 cup → 남김
    assert [f["name"] for f in MultiDetector([base, mine]).detect(None)] == ["cup"]


def test_names_are_person_plus_mine():
    m = MultiDetector([FakeDetector(BASE, []), FakeDetector(MINE, [])])
    assert m.names == ["person", *MINE]


def test_person_alone_still_found():
    """사람 감지(안전)는 내 모델이 아무것도 못 찾아도 그대로"""
    m = MultiDetector([FakeDetector(BASE, ["person"]), FakeDetector(MINE, [])])
    assert [f["name"] for f in m.detect(None)] == ["person"]


@pytest.mark.parametrize("name", [g for g, _ in classes.PHOTO_GROUPS])
def test_photo_group_names_cannot_become_objects(name):
    """background(물체 없음) · mixed(여러 개) 는 사진 폴더라 물체 목록에 못 넣음"""
    assert classes.check_new(name, ["cup"]) is not None


def test_normal_new_object_is_allowed():
    assert classes.check_new("medicine", ["cup"]) is None
