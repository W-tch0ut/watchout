// HeightTracker 테스트: 기압계로 손목이 내려간 높이(dropSince·dropBetween)와 기압계 살아 있음 판단.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class HeightTrackerTest {

    private fun feed(tl: BaroTimeline) = HeightTracker().also { h -> tl.run(h) { null as Unit? } }

    @Test
    fun `서 있다가 바닥에 누우면 0_7m 내려간 것으로 본다`() {
        val tl = BaroTimeline(0.8f).apply { hold(4000, 1f); hold(300, 1f, toHeightM = 0.1f); hold(2000, 1f) }
        val h = feed(tl)

        assertEquals(0.7f, h.dropSince(impactMs = 4300, nowMs = tl.t)!!, 0.02f)
    }

    @Test
    fun `손을 들고 손짓한 뒤 내리면 내려간 것으로 보지 않는다`() {
        // 팔 내림(0.8m) → 들어 올림(1.3m)에서 손짓 → 다시 내림
        val tl = BaroTimeline(0.8f).apply {
            hold(2000, 1f); hold(500, 1f, toHeightM = 1.3f); hold(1000, 1f); hold(500, 1f, toHeightM = 0.8f); hold(2000, 1f)
        }
        val h = feed(tl)

        // 손짓 충격은 들고 있을 때(3000ms)
        assertEquals(0f, h.dropSince(impactMs = 3000, nowMs = tl.t)!!, 0.05f)
    }

    @Test
    fun `기압 값이 없으면 모른다`() {
        val h = HeightTracker()
        assertNull(h.dropSince(1000, 2000))
        assertFalse(h.isLive(0))
    }

    @Test
    fun `기압이 2초 넘게 안 들어오면 멈춘 것으로 본다`() {
        val h = HeightTracker()
        h.onPressure(1000, 1013f)
        assertTrue(h.isLive(2500))
        assertFalse(h.isLive(3500))
    }

    @Test
    fun `40초 지난 기압 값은 버린다`() {
        val h = HeightTracker()
        h.onPressure(0, 1013f)
        h.onPressure(50_000, 1013f)
        assertNull(h.dropSince(impactMs = 1000, nowMs = 50_000))
    }

    @Test
    fun `앞뒤 긴 구간 평균으로 크게 내려간 것을 본다`() {
        // 0.8m에서 10초 → 1초 만에 0.1m로 → 20초 그대로
        val tl = BaroTimeline(0.8f).apply { hold(12_000, 1f); hold(1000, 1f, toHeightM = 0.1f); hold(20_000, 1f) }
        val h = feed(tl)

        assertEquals(0.7f, h.dropBetween(0, 10_000, 18_000, 33_000)!!, 0.02f)
        assertNull(h.dropBetween(0, 10_000, 40_000, 50_000)) // 뒤 구간 값이 없으면 모름
    }
}
