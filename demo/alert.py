"""낙상이 확인되면 119 시뮬레이션 기록에 남길 문자 본문을 만들고, 긴급 번호를 가려낸다 (#78).

demo/car.py가 쓴다. 실제로 보내는 일은 하지 않는다 (기록은 demo/outbox.py).

- 보호자 문자는 로봇카가 보내지 않는다. **환자 폰이 직접** 보낸다 (CLAUDE.md 팀 결정, #78).
- 119·112 같은 긴급 번호에는 **절대 실제로 보내지 않는다** (CLAUDE.md 규칙). 항상 시뮬레이션이다.
- 문자 본문은 폰 앱 SmsTemplate.compose(android/mobile/.../sms/SmsSettings.kt)와 같은 모양이다.
  한쪽을 바꾸면 다른 쪽도 맞춘다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

# ── 설정 ──────────────────────────────────────────────

# 실제로 연락하면 안 되는 긴급 번호 (국내·국외)
BLOCKED_NUMBERS = {"119", "112", "110", "111", "113", "117", "118", "122", "125", "911", "999"}

MAX_TEXT_CHARS = 1000  # 문자 본문 제한 (한글 1,000자)

# 문자로는 사진을 보내지 않는다. 사진은 보호자 앱(응급 알림)에서만 본다.
PHOTO_LINE = "사진은 WatchOut 앱 보호자 모드에서 확인하세요."


@dataclass(frozen=True)
class Profile:
    """보호 대상자 정보 (demo/config.json, Git에 올리지 않는다)"""

    name: str
    address: str
    note: str = ""


# ── 긴급 번호 막기 ────────────────────────────────────


def normalize_phone(phone: str) -> str:
    """숫자만 남긴다 (공백·하이픈 제거)."""
    return re.sub(r"\D", "", phone)


def is_blocked(phone: str) -> bool:
    """긴급 번호인지. 앞뒤 공백·하이픈을 빼고 비교한다."""
    return normalize_phone(phone) in BLOCKED_NUMBERS


# ── 문자 본문 ─────────────────────────────────────────


def compose_message(
    profile: Profile,
    when: datetime,
    impact_g: float,
    confirmed_by: str,
    moving: bool | None,
) -> str:
    """119 시뮬레이션에 남길 문자 본문 (폰이 보호자에게 보내는 문자와 같은 모양)"""
    lines = [
        "[WatchOut] 낙상사고가 일어났습니다.",
        f"- 대상: {profile.name or '(이름 없음)'}",
        f"- 시각: {when:%Y-%m-%d %H:%M:%S}",
        f"- 장소: {profile.address or '(주소 없음)'}",
        f"- 상황: 워치 충격 {impact_g:.1f}g, 10초간 응답 없음, {confirmed_by}",
    ]
    if moving is not None:
        lines.append(f"- 움직임: {'있음' if moving else '없음'}")
    if profile.note:
        lines.append(f"- 참고: {profile.note}")
    lines.append(PHOTO_LINE)
    text = "\n".join(lines)
    return text[:MAX_TEXT_CHARS]
