// StopNotice 시험 (#269): 로봇카 status로 멈춤 카드를 띄우고 닫는 규칙.
package com.watchout.mobile.car

import com.watchout.gesture.CarStatus
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class StopNoticeTest {

    private val obstacle = CarStatus("stopped", "앞이 막혔어요", reason = "obstacle", retry = true)

    @Test
    fun `까닭이 있으면 카드를 띄우고 아는 까닭은 짧은 글자를 붙인다`() {
        val n = StopNotice.next(null, obstacle)!!
        assertEquals("⏸ 멈췄어요 · 장애물", n.title)
        assertEquals("앞이 막혔어요", n.message)
        assertTrue(n.retryable)
    }

    @Test
    fun `모르는 까닭이면 글자 없이 차가 보낸 말만 보여 준다`() {
        val n = StopNotice.next(null, CarStatus("idle", "배터리가 부족해요", reason = "battery_low", retry = false))!!
        assertNull(n.reasonLabel)
        assertEquals("⏸ 멈췄어요", n.title)
        assertFalse(n.retryable)
    }

    @Test
    fun `retry를 안 보낸 차는 다시 하기를 보여 주지 않는다`() {
        assertFalse(StopNotice.next(null, CarStatus("stopped", "막힘", reason = "obstacle"))!!.retryable)
    }

    @Test
    fun `차가 다시 움직이면 닫는다`() {
        val n = StopNotice.next(null, obstacle)
        assertNull(StopNotice.next(n, CarStatus("moving", "사용자에게 가는 중")))
    }

    @Test
    fun `까닭 없는 서 있는 말에는 그대로 두고, retry를 적은 거절에는 닫는다`() {
        val n = StopNotice.next(null, obstacle)
        assertEquals(n, StopNotice.next(n, CarStatus("idle", "팔을 접었어요")))
        assertNull(StopNotice.next(n, CarStatus("idle", "다시 할 일이 없어요", retry = false)))
    }

    @Test
    fun `옛 차의 status로는 카드가 생기지 않는다`() {
        assertNull(StopNotice.next(null, CarStatus("stopped", "🚧 앞에 장애물이 있어 앞으로 못 가요")))
    }
}
