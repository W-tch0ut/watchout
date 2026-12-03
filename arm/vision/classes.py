"""물체 목록 (사진 모으기 23 · 이름표 24 · 학습 13 이 함께 쓰는 것)

dataset/classes.txt          영어 이름, 한 줄에 하나 — 순서 = 이름표 번호 (절대 순서 바꾸거나 지우지 않기)
dataset/class_names_ko.json  화면에 보일 한국어 이름 {"cup": "컵", ...}
dataset/images/<영어 이름>/  그 물체 사진 폴더
"""

import json
import re
from pathlib import Path

DEFAULT_KO = {"cup": "컵", "phone": "휴대폰", "remote": "리모컨", "glasses": "안경 케이스"}
# 물체 이름이 아닌 '사진 묶음' 폴더 (dataset/images/<이름>/) — 물체 목록(classes.txt)에는 넣지 않음
PHOTO_GROUPS = [("background", "∅ 물체 없음 (빈 바닥 · 모르는 물건)"), ("mixed", "★ 여러 개 함께")]
NAME_RULE = re.compile(
    r"[a-z][a-z0-9_]{0,30}"
)  # 영어 소문자로 시작, 영어 · 숫자 · _ (학습 프로그램 규칙)


def load_names(ds: Path) -> list:
    """classes.txt 의 영어 이름들 (없으면 빈 목록)"""
    try:
        return [
            n.strip()
            for n in (ds / "classes.txt").read_text(encoding="utf-8").splitlines()
            if n.strip()
        ]
    except OSError:
        return []


def load_ko(ds: Path) -> dict:
    ko = dict(DEFAULT_KO)
    try:
        ko.update(json.loads((ds / "class_names_ko.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return ko


def check_new(en: str, names: list):
    """새 영어 이름이 괜찮은지. 괜찮으면 None, 아니면 이유(한국어)"""
    if not NAME_RULE.fullmatch(en):
        return "영어 소문자로 시작하고, 영어 · 숫자 · _ 만 쓸 수 있어요 (예: medicine, tv_remote)"
    if en in names:
        return f"'{en}' 은 이미 있는 물체예요"
    if en in dict(PHOTO_GROUPS):
        return f"'{en}' 은 사진 묶음 폴더 이름이라 물체 이름으로 쓸 수 없어요"
    if en == "person":
        return "'person'(사람)은 기본 모델이 이미 찾아서 따로 배울 필요가 없어요"
    return None


def add(ds: Path, en: str, ko: str) -> list:
    """물체를 목록 맨 끝에 추가 (예전 이름표 번호가 그대로이도록). 반환: 새 영어 이름 목록"""
    en = en.strip().lower()
    names = load_names(ds)
    err = check_new(en, names)
    if err:
        raise ValueError(err)
    names.append(en)
    (ds / "classes.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    kos = load_ko(ds)
    kos[en] = (ko or "").strip() or en
    (ds / "class_names_ko.json").write_text(
        json.dumps(kos, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (ds / "images" / en).mkdir(parents=True, exist_ok=True)
    return names


def ask_and_add(ds: Path, parent):
    """화면에서 영어 · 한국어 이름을 물어보고 추가. 반환: (영어, 한국어) 또는 None(취소 · 잘못된 이름)"""
    from tkinter import messagebox, simpledialog

    names = load_names(ds)
    en = simpledialog.askstring(
        "물체 추가 ①",
        "영어 이름 (소문자 · 숫자 · _ 만, 예: medicine, tv_remote)\n"
        "학습 프로그램이 이 이름을 그대로 씁니다",
        parent=parent,
    )
    if en is None:
        return None
    en = en.strip().lower()
    err = check_new(en, names)
    if err:
        messagebox.showwarning("이름 확인", err, parent=parent)
        return None
    ko = simpledialog.askstring(
        "물체 추가 ②", f"'{en}' 의 한국어 이름 (화면에만 보임, 예: 약통)", parent=parent
    )
    if ko is None:
        return None
    add(ds, en, ko)
    return en, (ko.strip() or en)
