// MotionProbe(개발자 모드 측정 도구) 테스트: 1초 구간 요약과 낙상 "정지" 기준 비교.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class MotionProbeTest {

    /** 50Hz(20ms)로 [ms] 동안 샘플을 넣고 나온 요약을 모은다. [g]·[gyro]는 샘플 번호로 정한다 */
    private fun feed(
        probe: MotionProbe,
        fromMs: Long,
        ms: Long,
        g: (Int) -> Float,
        gyro: (Int) -> Float,
    ): List<MotionProbe.Summary> {
        val out = mutableListOf<MotionProbe.Summary>()
        var i = 0
        var t = fromMs
        while (t < fromMs + ms) {
            probe.onSample(SensorSample(t, 0f, 0f, g(i) * 9.81f, gyro(i), 0f, 0f))?.let(out::add)
            t += 20
            i++
        }
        return out
    }

    @Test
    fun `가만히 있으면 흔들림이 0에 가깝고 낙상 정지 기준도 지킨다`() {
        val probe = MotionProbe()
        val out = feed(probe, 0, 3020, { 1f }, { 0.05f })

        assertEquals(3, out.size) // 0~1초, 1~2초, 2~3초 구간
        val s = out.first()
        assertEquals(0L, s.startMs)
        assertEquals(50, s.samples)
        assertEquals(0f, s.accStdG, 0.001f)
        assertEquals(0.05f, s.gyroMean, 0.001f)
        assertTrue(s.stillByFallRule)
    }

    @Test
    fun `흔들면 흔들림과 자이로가 커지고 정지 기준을 못 지킨다`() {
        val probe = MotionProbe()
        // 0.6g ↔ 1.4g 번갈아, 자이로 0 ↔ 3 rad/s 번갈아
        val s = feed(probe, 0, 1020, { if (it % 2 == 0) 0.6f else 1.4f }, { if (it % 2 == 0) 0f else 3f }).single()

        assertEquals(0.4f, s.accStdG, 0.001f)
        assertEquals(0.4f, s.accMaxDevG, 0.001f)
        assertEquals(1.5f, s.gyroMean, 0.001f)
        assertEquals(3f, s.gyroMax, 0.001f)
        assertFalse(s.stillByFallRule)
    }

    @Test
    fun `기압이 오르면 높이가 내려간 것으로, 기압 값이 없으면 모름으로 요약한다`() {
        val probe = MotionProbe()
        assertNull(feed(probe, 0, 1020, { 1f }, { 0f }).single().heightCm) // 기압 값 없음

        probe.onPressure(1000.00f) // 기준
        probe.onPressure(1000.12f) // 12Pa 오름 → 1m 내려감. 평균 1000.06 → 50cm 아래
        val s = feed(probe, 1020, 1000, { 1f }, { 0f }).single()
        assertEquals(-50f, s.heightCm!!, 1f)
        assertTrue(s.toString().endsWith("h=-50cm"))
    }

    @Test
    fun `구간이 끝나야 요약하고, 리셋하면 처음부터 센다`() {
        val probe = MotionProbe()
        assertEquals(emptyList<MotionProbe.Summary>(), feed(probe, 0, 900, { 1f }, { 0f }))

        probe.reset()
        assertNull(probe.onSample(SensorSample(5000, 0f, 0f, 9.81f, 0f, 0f, 0f)))
        val s = feed(probe, 5020, 1000, { 1f }, { 0f }).single()
        assertEquals(5000L, s.startMs)
    }
}
