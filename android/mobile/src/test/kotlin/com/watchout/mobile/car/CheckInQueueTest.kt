// CheckInQueue 시험: 바쁠 때 보러 오기를 2분까지 기다렸다 보내기 (#141).
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 로봇카가 바쁠 때 "보러 오기"를 2분까지 기다렸다가 보내는지 (#141) */
class CheckInQueueTest {
    private val q = CheckInQueue(waitMs = 120_000)

    @Test
    fun `로봇카가 일을 마치면 기다리던 보러 오기를 보낸다`() {
        q.hold("look", nowMs = 0)
        assertNull(q.onCarState("moving", nowMs = 30_000)) // 아직 바쁨
        assertEquals("look", q.onCarState("idle", nowMs = 60_000))
        assertFalse(q.waiting)
        assertNull(q.onCarState("idle", nowMs = 61_000)) // 한 번만 보낸다
    }

    @Test
    fun `2분이 지나면 보내지 않고 버린다`() {
        q.hold("look", nowMs = 0)
        assertNull(q.onCarState("arrived", nowMs = 121_000))
        assertTrue(q.expire(nowMs = 121_000))
        assertFalse(q.expire(nowMs = 122_000)) // 버렸다는 말은 한 번만
        assertFalse(q.waiting)
    }

    @Test
    fun `2분 안에 보냈으면 버렸다고 하지 않는다`() {
        q.hold("look", nowMs = 0)
        q.onCarState("idle", nowMs = 10_000)
        assertFalse(q.expire(nowMs = 121_000))
    }

    @Test
    fun `새 보러 오기가 오면 앞의 것을 바꾸고 2분을 다시 센다`() {
        q.hold("old", nowMs = 0)
        q.hold("new", nowMs = 100_000)
        assertFalse(q.expire(nowMs = 130_000))
        assertEquals("new", q.onCarState("idle", nowMs = 200_000))
    }
}
