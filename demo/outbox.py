"""119 시뮬레이션 기록: 보낼 내용을 demo/outbox 폴더에 파일로 남긴다 (실제로 보내지 않는다, #78).

demo/car.py가 쓴다. outbox 폴더는 Git에 올리지 않는다.

보호자 문자는 로봇카(PC 데모)가 보내지 않는다. 환자 폰이 직접 보낸다 (CLAUDE.md 팀 결정, #78).
그래서 문자 API(Solapi) 발송 코드는 지웠다.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path


def save_to_outbox(outbox: Path, to: str, label: str, text: str, photo: Path | None) -> Path:
    """시뮬레이션: 보낼 내용을 파일로 남긴다. 사진이 있으면 옆에 복사한다."""
    outbox.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = outbox / f"sim__{stamp}__{label}.txt"
    lines = [
        f"받는 곳: {label} ({to}) — 시뮬레이션, 실제로 보내지 않음",
        f"사진: {photo.name if photo else '없음'}",
        "",
        text,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if photo is not None and photo.exists():
        shutil.copy(photo, outbox / f"{path.stem}{photo.suffix}")
    return path
