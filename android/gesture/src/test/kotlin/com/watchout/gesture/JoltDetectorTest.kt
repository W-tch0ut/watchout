package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class JoltDetectorTest {

    /** 가속도 크기만 정하는 가짜 샘플 (Z축에 몰아 넣는다), 20ms 간격 */
    private class Timeline {
        var t = 0L
        val samples = mutableListOf<SensorSample>()
        fun hold(ms: Long, accelG: Float) {
            val end = t + ms
            while (t < end) {
                samples += SensorSample(t, 0f, 0f, accelG * 9.81f, 0f, 0f, 0f)
                t += 20
            }
        }
    }

    private fun jolts(tl: Timeline, d: JoltDetector = JoltDetector()) = tl.samples.mapNotNull { d.onSample(it) }

    @Test
    fun `털썩 주저앉으면(짧은 자유낙하 뒤 충격) 보러 온다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(160, 0.3f); hold(60, 2.6f); hold(1000, 1f) }

        val found = jolts(tl)
        assertEquals(1, found.size)
        assertEquals(2.6f, found.single(), 0.01f)
    }

    @Test
    fun `실제 측정값 - 매트리스에 털썩(0_24초 가벼움, 1_85g)은 잡는다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(240, 0.27f); hold(40, 1.85f); hold(1000, 1f) }

        assertEquals(1, jolts(tl).size)
    }

    @Test
    fun `실제 측정값 - 세게 한 손짓(0_04초 가벼움, 3_3g)은 무시한다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(40, 0.27f); hold(40, 3.3f); hold(1000, 1f) }

        assertEquals(emptyList<Float>(), jolts(tl))
    }

    @Test
    fun `손짓처럼 세게 휘둘러도 자유낙하가 짧으면 오지 않는다`() {
        // "이리 와" 손짓: 손목을 휙 내릴 때 잠깐(80ms) 가벼워졌다가 5g
        val tl = Timeline().apply { hold(1000, 1f); hold(80, 0.4f); hold(60, 3.5f); hold(1000, 1f) }

        assertEquals(emptyList<Float>(), jolts(tl))
    }

    @Test
    fun `자유낙하 없이 충격만 있으면 오지 않는다 (손을 세게 내려놓기)`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(60, 3.5f); hold(1000, 1f) }

        assertEquals(emptyList<Float>(), jolts(tl))
    }

    @Test
    fun `떨어지고 한참 뒤의 충격은 같은 일로 보지 않는다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(200, 0.3f); hold(1500, 1f); hold(60, 3f) }

        assertEquals(emptyList<Float>(), jolts(tl))
    }

    // ---------- 기압계(높이) 경로 ----------

    private fun joltsWithHeight(tl: BaroTimeline): List<Float> {
        val h = HeightTracker()
        val d = JoltDetector(height = h)
        return tl.run(h) { d.onSample(it) }
    }

    @Test
    fun `자유낙하 없이 털썩 앉아도(1_9g, 0_4m 내려감) 보러 온다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(4000, 1f); hold(300, 1.1f, toHeightM = 0.4f); hold(60, 1.9f)
            hold(3000, 1f, gyro = 1f) // 앉아서 움직여도 보러 온다 (가만히 있을 필요 없음)
        }

        val found = joltsWithHeight(tl)
        assertEquals(1, found.size)
        assertEquals(1.9f, found.single(), 0.01f)
    }

    @Test
    fun `손을 들고 세게 손짓한 뒤 내리면 오지 않는다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(3000, 1f); hold(500, 1.1f, toHeightM = 1.3f); hold(60, 3.3f)
            hold(500, 1.1f, toHeightM = 0.8f); hold(4000, 1f)
        }

        assertEquals(emptyList<Float>(), joltsWithHeight(tl))
    }

    @Test
    fun `소파에 가볍게 앉기(0_2m 내려감)도 보러 온다`() {
        val tl = BaroTimeline(0.8f).apply { hold(4000, 1f); hold(300, 1.1f, toHeightM = 0.6f); hold(60, 1.8f); hold(3000, 1f) }

        assertEquals(1, joltsWithHeight(tl).size)
    }

    @Test
    fun `센 충격(4g 넘음)은 높이와 상관없이 보러 온다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(40, 9f); hold(1000, 1f) }

        assertEquals(1, jolts(tl).size)
    }

    @Test
    fun `높이가 그대로인 충격(책상 치기)은 오지 않는다`() {
        val tl = BaroTimeline(0.8f).apply { hold(4000, 1f); hold(60, 3.5f); hold(4000, 1f) }

        assertEquals(emptyList<Float>(), joltsWithHeight(tl))
    }

    @Test
    fun `한 번 부르면 20초 동안은 다시 부르지 않는다`() {
        val d = JoltDetector()
        val first = Timeline().apply { hold(500, 1f); hold(160, 0.3f); hold(60, 3f); hold(500, 1f) }
        assertNotNull(jolts(first, d).firstOrNull())

        // 10초 뒤 또 쿵 → 무시
        val again = Timeline().apply {
            t = first.t + 10_000
            hold(500, 1f); hold(160, 0.3f); hold(60, 3f); hold(500, 1f)
        }
        assertNull(jolts(again, d).firstOrNull())

        // 20초 지나 쿵 → 다시 부른다
        val later = Timeline().apply {
            t = first.t + 30_000
            hold(500, 1f); hold(160, 0.3f); hold(60, 3f); hold(500, 1f)
        }
        assertNotNull(jolts(later, d).firstOrNull())
    }
}
