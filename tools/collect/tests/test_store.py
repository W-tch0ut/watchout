"""이름표 저장·읽기 테스트 (#236). tmp 폴더에만 쓴다."""

import csv
import json

import pytest

from tools.collect import store
from tools.collect.tests.fake import Rec


def _items(r: Rec):
    return [
        {
            "mark_text": "앞으로 넘어짐",
            "mark_ms": r.ms(20),
            "label": "앞으로 넘어짐",
            "kind": "fall",
            "event_ms": r.ms(10),
            "start_ms": r.ms(10),
            "end_ms": r.ms(10),
            "peak_ms": r.ms(10),
            "accepted": True,
        },
        {"mark_text": "주저앉음", "mark_ms": r.ms(25), "label": "", "event_ms": None},
    ]


def test_save_writes_copy_json_and_csv(tmp_path):
    r = Rec(30)
    src = tmp_path / "in" / "collect__fall__20261210-141530.csv"
    src.parent.mkdir()
    r.write(src, "fall")
    out = store.save(src, "fall", _items(r), root=tmp_path / "collect", day="20261210")
    assert out == (tmp_path / "collect" / "20261210").resolve()
    assert (out / src.name).read_bytes() == src.read_bytes()
    rows = json.loads((out / "labels.json").read_text(encoding="utf-8"))
    assert len(rows) == 2 and rows[0]["source_file"] == src.name
    assert rows[1]["label"] == "주저앉음" and rows[1]["accepted"] is False
    assert rows[1]["kind"] == "fall"
    with open(out / "labels.csv", encoding="utf-8") as f:
        table = list(csv.reader(f))
    assert table == [
        ["event_ms", "label", "kind", "source_file"],
        [str(r.ms(10)), "앞으로 넘어짐", "fall", src.name],
    ]


def test_resave_replaces_same_file_only_and_load_labels(tmp_path):
    r = Rec(5)
    a = tmp_path / "collect__fall__20261210-100000.csv"
    b = tmp_path / "collect__daily__20261210-110000.csv"
    r.write(a)
    r.write(b)
    root = tmp_path / "collect"
    store.save(a, "fall", _items(r), root=root, day="20261210")
    store.save(
        b,
        "daily",
        [{"mark_ms": 1, "label": "박수", "event_ms": 5, "accepted": True}],
        root=root,
        day="20261210",
    )
    store.save(a, "fall", _items(r)[:1], root=root, day="20261210")  # a를 다시 저장
    got = store.load_labels(root)
    assert sorted(x["label"] for x in got) == ["박수", "앞으로 넘어짐"]
    assert all(x["path"].endswith(x["source_file"]) for x in got)
    assert len(store.load_labels(root, accepted_only=False)) == 2
    assert store.load_labels(tmp_path / "없음") == []


def test_refuses_repo_folders_outside_data():
    with pytest.raises(ValueError):
        store.check_root(store.REPO / "tools")
    assert store.check_root(store.DEFAULT_ROOT) == store.DEFAULT_ROOT.resolve()


def test_data_folder_is_git_ignored():
    lines = (store.REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/" in [x.strip() for x in lines]
