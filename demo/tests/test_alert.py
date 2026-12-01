"""demo.alert / demo.outbox 테스트: 문자 내용, 119 차단, 시뮬레이션 기록.

보호자 문자는 폰이 보낸다(#78). 로봇카(PC 데모)에는 문자 발송 경로가 없다.
"""

from datetime import datetime

from demo import outbox
from demo.alert import MAX_TEXT_CHARS, PHOTO_LINE, Profile, compose_message, is_blocked
from demo.outbox import save_to_outbox

PROFILE = Profile(name="홍길동", address="서울시 어딘가", note="고혈압")


def test_message_contains_who_when_where_and_situation():
    text = compose_message(PROFILE, datetime(2026, 11, 27, 13, 5, 9), 3.04, "카메라 확인", False)

    assert text.startswith("[WatchOut] 낙상사고가 일어났습니다.")
    assert "- 대상: 홍길동" in text
    assert "- 시각: 2026-11-27 13:05:09" in text
    assert "- 장소: 서울시 어딘가" in text
    assert "워치 충격 3.0g" in text and "카메라 확인" in text
    assert "- 움직임: 없음" in text
    assert "- 참고: 고혈압" in text


def test_message_points_to_app_for_photo_same_as_phone():
    """사진은 문자로 보내지 않는다. 폰 SmsTemplate.PHOTO_LINE과 같은 문장이다."""
    text = compose_message(PROFILE, datetime(2026, 1, 1), 1.0, "x", None)

    assert text.endswith(PHOTO_LINE)
    assert PHOTO_LINE == "사진은 WatchOut 앱 보호자 모드에서 확인하세요."


def test_empty_profile_is_marked():
    text = compose_message(Profile(name="", address=""), datetime(2026, 1, 1), 1.0, "x", None)

    assert "- 대상: (이름 없음)" in text and "- 장소: (주소 없음)" in text


def test_message_is_cut_to_sms_limit():
    long_note = Profile(name="a", address="b", note="가" * 2000)

    assert len(compose_message(long_note, datetime(2026, 1, 1), 1.0, "x", None)) == MAX_TEXT_CHARS


def test_emergency_numbers_are_blocked_in_any_format():
    for phone in ["119", " 1 1 9 ", "1-1-9", "112", "911"]:
        assert is_blocked(phone), phone
    assert not is_blocked("010-1234-5678")


def test_outbox_saves_text_and_copies_photo(tmp_path):
    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"jpg")

    path = save_to_outbox(tmp_path / "outbox", "119", "119", "본문", photo)

    content = path.read_text(encoding="utf-8")
    assert "받는 곳: 119 (119)" in content and "실제로 보내지 않음" in content
    assert content.rstrip().endswith("본문")
    assert (path.parent / f"{path.stem}.jpg").read_bytes() == b"jpg"


def test_demo_car_has_no_sms_sending_path():
    """팀 결정(CLAUDE.md): 로봇카·PC 데모에는 문자 발송 경로를 만들지 않는다."""
    assert not hasattr(outbox, "SolapiSender")
