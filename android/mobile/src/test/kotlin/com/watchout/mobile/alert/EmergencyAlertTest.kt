// EmergencyAlert 주변 값 시험: 시각 글자, 출처 읽기, 사진 비교 (#50).
package com.watchout.mobile.alert

import com.watchout.mobile.auth.AppUser
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.ZoneId
import java.time.ZonedDateTime

class EmergencyAlertTest {

    @Test
    fun `시각은 월·일 시·분으로, 모르면 방금으로 보여준다`() {
        val seoul = ZoneId.of("Asia/Seoul")
        val millis = ZonedDateTime.of(2026, 11, 27, 14, 3, 0, 0, seoul).toInstant().toEpochMilli()
        assertEquals("11/27 14:03", AlertFormat.time(millis, seoul))
        assertEquals("방금", AlertFormat.time(null, seoul))
    }

    @Test
    fun `알림 출처 값을 읽고, 없으면 로봇카로, 모르는 값은 확인 못 한 의심으로 본다 (#257)`() {
        assertEquals(AlertSource.TEST, AlertSource.fromFirestore("test"))
        assertEquals(AlertSource.ROBOT, AlertSource.fromFirestore("robot"))
        assertEquals(AlertSource.ROBOT, AlertSource.fromFirestore(null))
        assertEquals(AlertSource.UNCHECKED, AlertSource.fromFirestore("unchecked"))
        assertEquals(AlertSource.UNCHECKED, AlertSource.fromFirestore("someday_new"))
    }

    @Test
    fun `로봇카가 확인하지 못한 낙상 의심은 쓰러짐 확인이라고 하지 않고 움직임도 적지 않는다`() {
        val alert = EmergencyAlert("a", "p", null, moving = false, source = AlertSource.UNCHECKED, photo = null, ackedByName = null)

        assertEquals("⚠ 홍길동님 낙상 의심 (로봇카가 확인하지 못함)", AlertFormat.title("홍길동", AlertSource.UNCHECKED))
        assertEquals("🚨 홍길동님 쓰러짐 확인", AlertFormat.title("홍길동", AlertSource.ROBOT))
        assertEquals("🚨 홍길동님 쓰러짐 확인 [테스트]", AlertFormat.title("홍길동", AlertSource.TEST))
        assertFalse(AlertFormat.detail(alert).contains("움직임"))
        assertEquals("방금 · 움직임 없음", AlertFormat.detail(alert.copy(source = AlertSource.ROBOT)))
    }

    private fun alert(createdAt: Long?, reason: CloseReason? = null, by: String? = null) = EmergencyAlert(
        id = "a1", patientUid = "mom", createdAtMillis = createdAt, moving = false,
        source = AlertSource.ROBOT, photo = null, ackedByName = null,
        closedByName = by, closedReason = reason, closedAtMillis = createdAt,
    )

    @Test
    fun `마무리 버튼은 아직 마무리 안 한 하루 안의 알림에만 보인다 (#275)`() {
        val day = EmergencyAlert.CLOSE_WINDOW_MS
        assertTrue(alert(createdAt = 1_000).canClose(1_000 + day - 1))
        assertFalse(alert(createdAt = 1_000).canClose(1_000 + day))
        assertTrue(alert(createdAt = null).canClose(5_000)) // 방금 만들어 시각을 아직 모름
        assertFalse(alert(createdAt = 1_000, reason = CloseReason.ENDED, by = "김딸").canClose(2_000))
    }

    @Test
    fun `마무리 줄은 누가 어떻게 했는지, 신고는 시뮬레이션이라고 쓴다 (#275)`() {
        assertNull(AlertFormat.closed(alert(1_000)))
        assertEquals(
            "✅ 김딸님이 상황을 종료했어요. 로봇카는 팔을 접고 집으로 가요",
            AlertFormat.closed(alert(1_000, CloseReason.ENDED, "김딸")),
        )
        val reported = AlertFormat.closed(alert(1_000, CloseReason.REPORTED, " "))!!
        assertTrue(reported.startsWith("🚑 보호자님이 119에 신고했어요"))
        assertTrue(reported.contains("실제로 연락하지 않았어요"))
    }

    @Test
    fun `모르는 마무리 값은 상황 종료로 읽는다`() {
        assertNull(CloseReason.fromFirestore(null))
        assertEquals(CloseReason.REPORTED, CloseReason.fromFirestore("reported"))
        assertEquals(CloseReason.ENDED, CloseReason.fromFirestore("something_new"))
    }

    @Test
    fun `사진은 내용이 같으면 같은 사진이다`() {
        assertEquals(AlertPhoto(byteArrayOf(1, 2, 3)), AlertPhoto(byteArrayOf(1, 2, 3)))
        assertNotEquals(AlertPhoto(byteArrayOf(1, 2, 3)), AlertPhoto(byteArrayOf(1, 2)))
    }

    @Test
    fun `보여줄 이름은 계정 이름, 없으면 이메일 앞부분`() {
        assertEquals("홍길동", AppUser("u", "hong@example.com", " 홍길동 ").shownName)
        assertEquals("hong", AppUser("u", "hong@example.com", null).shownName)
        assertEquals("가족", AppUser("u", null, "").shownName)
    }
}
