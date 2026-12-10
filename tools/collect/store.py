"""확인한 이름표 저장·읽기 (#236).

    data/collect/<YYYYMMDD>/
        collect__fall__20261210-141530.csv   워치 기록 복사본
        labels.json   이름표마다 {표시 글자·시각, 고른 일의 시작·끝·꼭대기, 종류, 받아들임}
        labels.csv    받아들인 것만: event_ms,label,kind,source_file

data/ 는 .gitignore에 있어 Git에 올라가지 않는다. 리포 안에서는 data/ 밖에 쓰지 않는다.
나중에 학습할 때는 load_labels()로 읽는다.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / "data" / "collect"
LABELS_JSON = "labels.json"
LABELS_CSV = "labels.csv"
FIELDS = (
    "source_file",
    "kind",
    "mark_text",
    "mark_ms",
    "label",
    "event_ms",
    "start_ms",
    "end_ms",
    "peak_ms",
    "accepted",
)


def check_root(root: Path) -> Path:
    """리포 안이면 data/ 아래만 허락한다 (기록이 Git에 섞이지 않게)"""
    root = Path(root).resolve()
    data = (REPO / "data").resolve()
    inside_repo = root == REPO or REPO in root.parents
    if inside_repo and not (root == data or data in root.parents):
        raise ValueError(f"리포 안에서는 data/ 아래에만 저장해요: {root}")
    return root


def day_of(ms: float) -> str:
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%Y%m%d")


def _clean(item: dict, source: str) -> dict:
    out = {k: item.get(k) for k in FIELDS}
    out["source_file"] = source
    out["accepted"] = bool(item.get("accepted"))
    out["label"] = str(item.get("label") or item.get("mark_text") or "").strip()
    out["mark_text"] = str(item.get("mark_text") or "")
    for k in ("mark_ms", "event_ms", "start_ms", "end_ms", "peak_ms"):
        v = out[k]
        out[k] = int(v) if v is not None and v != "" else None
    return out


def save(
    session_csv: str | Path,
    kind: str,
    items: list[dict],
    root: str | Path = DEFAULT_ROOT,
    day: str | None = None,
) -> Path:
    """기록 하나의 이름표를 저장한다. 같은 기록을 다시 저장하면 그 기록 몫만 바꾼다."""
    src = Path(session_csv)
    root = check_root(Path(root))
    if day is None:
        times = [i.get("mark_ms") for i in items if i.get("mark_ms")]
        day = day_of(min(times)) if times else dt.date.today().strftime("%Y%m%d")
    out = root / day
    out.mkdir(parents=True, exist_ok=True)
    dst = out / src.name
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)

    rows = [r for r in _read_json(out) if r.get("source_file") != src.name]
    for it in items:
        row = _clean(it, src.name)
        row["kind"] = row["kind"] or kind
        rows.append(row)
    rows.sort(key=lambda r: (r["source_file"], r.get("mark_ms") or 0))
    with open(out / LABELS_JSON, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    with open(out / LABELS_CSV, "w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f, lineterminator="\n")
        wr.writerow(["event_ms", "label", "kind", "source_file"])
        for r in rows:
            if r["accepted"] and r.get("event_ms") is not None:
                wr.writerow([r["event_ms"], r["label"], r["kind"], r["source_file"]])
    return out


def _read_json(folder: Path) -> list[dict]:
    p = folder / LABELS_JSON
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load_labels(root: str | Path = DEFAULT_ROOT, accepted_only: bool = True) -> list[dict]:
    """data/collect 아래 모든 날짜의 이름표. 각 항목에 기록 파일 경로(`path`)를 붙인다."""
    root = Path(root)
    out: list[dict] = []
    if not root.exists():
        return out
    for p in sorted(root.glob(f"*/{LABELS_JSON}")):
        for r in _read_json(p.parent):
            if accepted_only and not r.get("accepted"):
                continue
            r = dict(r)
            r["path"] = str(p.parent / r["source_file"])
            out.append(r)
    return out
