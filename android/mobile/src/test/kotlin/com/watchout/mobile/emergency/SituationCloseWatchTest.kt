// [SituationCloseWatch] 테스트 (#275): 보호자 마무리를 로봇카에 방금 것만, 한 번만 전한다.
package com.watchout.mobile.emergency

import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.alert.CloseReason
import com.watchout.mobile.alert.EmergencyAlert
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class SituationCloseWatchTest {
    private val now = 10_000_000L

    private fun alert(id: String, closedAt: Long?, reason: CloseReason? = CloseReason.ENDED, by: String? = "김딸") =
        EmergencyAlert(
            id = id, patientUid = "mom", createdAtMillis = 1_000, moving = false,
            source = AlertSource.ROBOT, photo = null, ackedByName = null,
            closedByName = if (reason == null) null else by,
            closedReason = reason,
            closedAtMillis = if (reason == null) null else closedAt,
        )

    @Test
    fun `방금 마무리한 알림은 한 번만 보낸다`() {
        val watch = SituationCloseWatch()
        val list = listOf(alert("a1", closedAt = now - 1_000))

        assertEquals(listOf("a1"), watch.take(list, now).map { it.id })
        // 다른 알림이 바뀌어 목록이 다시 와도 같은 알림은 다시 보내지 않는다
        assertTrue(watch.take(list + alert("a2", null, reason = null), now + 500).isEmpty())
    }

    @Test
    fun `아직 마무리 안 했거나 오래된 마무리는 따르지 않는다`() {
        val watch = SituationCloseWatch()
        val old = alert("old", closedAt = now - SituationCloseWatch.FRESH_MS - 1)
        val open = alert("open", closedAt = null, reason = null)
        val noTime = alert("noTime", closedAt = null)

        assertTrue(watch.take(listOf(old, open, noTime), now).isEmpty())
    }

    @Test
    fun `서버 시각이 폰보다 조금 앞서도 따른다`() {
        val watch = SituationCloseWatch()
        assertEquals(1, watch.take(listOf(alert("a1", closedAt = now + 3_000)), now).size)
    }

    @Test
    fun `기록과 환자 폰 알림 글`() {
        val ended = alert("a1", now)
        val reported = alert("a2", now, CloseReason.REPORTED, by = "")

        assertEquals("✅ 김딸님이 상황을 종료했어요 → 로봇카: 팔 접고 집으로", SituationCloseWatch.log(ended, sent = true))
        assertEquals(
            "🚑 보호자님이 119에 신고했어요 (시뮬레이션) (로봇카에 연결되지 않아 집으로 보내지 못했어요)",
            SituationCloseWatch.log(reported, sent = false),
        )
        assertEquals("✅ 상황이 끝났어요", SituationCloseWatch.notice(ended)!!.title)
        assertNull(SituationCloseWatch.notice(reported)) // 직접 신고는 환자 폰에 띄우지 않는다 (사용자 결정)
    }
}
