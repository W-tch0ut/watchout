// ImpactProbe(개발자 모드 측정 도구) 테스트: 충격 직전 가벼웠던 시간 요약.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class ImpactProbeTest {

    private fun run(vararg parts: Pair<Long, Float>): List<ImpactProbe.Summary> {
        val probe = ImpactProbe()
        var t = 0L
        val out = mutableListOf<ImpactProbe.Summary>()
        for ((ms, g) in parts) {
            val end = t + ms
            while (t < end) {
                probe.onSample(SensorSample(t, 0f, 0f, g * 9.81f, 0f, 0f, 0f))?.let(out::add)
                t += 20
            }
        }
        return out
    }

    @Test
    fun `충격 직전 얼마나 가벼웠는지 요약한다`() {
        val s = run(1000L to 1f, 200L to 0.4f, 40L to 3f, 500L to 1f).single()

        assertEquals(3f, s.peakG, 0.01f)
        assertEquals(0.4f, s.minG, 0.01f)
        assertEquals(180L, s.below05Ms) // 20ms 간격 샘플 10개 → 첫 샘플부터 180ms
        assertEquals(180L, s.below08Ms)
    }

    @Test
    fun `작은 움직임은 요약하지 않고, 같은 충격은 한 번만 센다`() {
        assertEquals(emptyList<ImpactProbe.Summary>(), run(1000L to 1f, 100L to 1.5f, 500L to 1f))
        assertEquals(1, run(500L to 1f, 100L to 3f, 500L to 1f).size)
        assertNull(ImpactProbe().onSample(SensorSample(0, 0f, 0f, 30f, 0f, 0f, 0f))) // 비교할 앞 샘플이 없음
    }
}
