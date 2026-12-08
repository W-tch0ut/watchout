// FallDetector·FallAlertTimer 테스트: 자유낙하 + 충격 + 정지 판단, 손짓 거르기, 기압계 경로, 10초 취소 판정 (#45).
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class FallDetectorTest {

    private val g = 9.81f

    /** 가속도 크기만 정하는 가짜 샘플 (Z축에 몰아 넣는다) */
    private class Timeline {
        var t = 0L
        val samples = mutableListOf<SensorSample>()
        fun hold(ms: Long, accelG: Float, gyro: Float = 0f) {
            val end = t + ms
            while (t < end) {
                samples += SensorSample(t, 0f, 0f, accelG * 9.81f, gyro, 0f, 0f)
                t += 20
            }
        }
    }

    private fun detect(tl: Timeline): Float? {
        val d = FallDetector()
        return tl.samples.firstNotNullOfOrNull { d.onSample(it) }
    }

    @Test
    fun `자유낙하 → 충격 → 가만히 누워 있음은 낙상이다`() {
        val tl = Timeline().apply {
            hold(1000, 1f)
            hold(300, 0.2f) // 떨어지는 중
            hold(60, 3.5f) // 바닥에 부딪힘
            hold(3500, 1f) // 움직이지 않음
        }

        val impact = detect(tl)
        assertNotNull(impact)
        assertEquals(3.5f, impact!!, 0.01f)
    }

    @Test
    fun `실제 측정값 - 매트리스에 넘어져(0_24초 가벼움, 1_9g) 가만히 있으면 낙상이다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(240, 0.27f); hold(40, 1.9f); hold(3500, 1f) }

        assertNotNull(detect(tl))
    }

    @Test
    fun `손짓처럼 세게 휘두른 뒤 팔을 멈춰도 낙상이 아니다`() {
        // 실제 워치에서 "이리 와" 손짓이 낙상으로 잡힌 경우: 자유낙하 없이 5g 충격 → 가만히
        val tl = Timeline().apply {
            hold(1000, 1f)
            hold(80, 0.4f) // 손목을 휙 내릴 때 잠깐 가벼워짐 (짧음)
            hold(60, 5.0f)
            hold(4000, 1f)
        }

        assertNull(detect(tl))
    }

    @Test
    fun `쓰러진 뒤 2초 만에 움직이면 아직 낙상으로 보지 않는다`() {
        val tl = Timeline().apply {
            hold(1000, 1f); hold(300, 0.2f); hold(60, 3.5f)
            hold(2000, 1f) // 2초 가만히
            hold(6000, 1f, gyro = 2f) // 그 뒤 움직임
        }

        assertNull(detect(tl))
    }

    @Test
    fun `충격 뒤 바로 움직이면(일어남) 낙상이 아니다`() {
        val tl = Timeline().apply {
            hold(1000, 1f); hold(300, 0.2f); hold(60, 3.5f)
            hold(6000, 1f, gyro = 2f) // 계속 움직임
        }

        assertNull(detect(tl))
    }

    @Test
    fun `손을 세게 내려놓는 정도의 충격만으로는 낙상이 아니다`() {
        // 자유낙하 없음 + 큰 충격
        val tl = Timeline().apply { hold(1000, 1f); hold(60, 4.0f); hold(4000, 1f) }

        assertNull(detect(tl))
    }

    @Test
    fun `아주 짧은 무중력(손목 휙)은 자유낙하로 보지 않는다`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(100, 0.2f); hold(60, 3.5f); hold(4000, 1f) }

        assertNull(detect(tl))
    }

    // ── 기압계(높이) 경로 ──

    private fun detectWithHeight(tl: BaroTimeline): Float? {
        val h = HeightTracker()
        val d = FallDetector(height = h)
        return tl.run(h) { d.onSample(it) }.firstOrNull()
    }

    @Test
    fun `실제 측정값 - 자유낙하 없이 넘어져도(2_4g) 바닥 높이로 내려가 가만히 있으면 낙상이다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(4000, 1f) // 서 있음
            hold(400, 1.2f, toHeightM = 0.15f) // 팔로 짚으며 쓰러짐 (가벼워지지 않음)
            hold(60, 2.4f) // 바닥에 닿음
            hold(4000, 1f) // 가만히 누워 있음
        }

        assertEquals(2.4f, detectWithHeight(tl)!!, 0.01f)
    }

    @Test
    fun `손을 들고 세게 손짓한 뒤 팔을 내리고 멈춰도 낙상이 아니다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(3000, 1f)
            hold(500, 1.1f, toHeightM = 1.3f) // 손 들기
            hold(60, 3.3f) // "이리 와" 손짓
            hold(500, 1.1f, toHeightM = 0.8f) // 손 내리기
            hold(4000, 1f) // 가만히
        }

        assertNull(detectWithHeight(tl))
    }

    @Test
    fun `넘어져도 바로 움직이면(일어남) 낙상이 아니다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(4000, 1f); hold(400, 1.2f, toHeightM = 0.15f); hold(60, 2.4f)
            hold(8000, 1f, gyro = 2f) // 계속 움직임
        }

        assertNull(detectWithHeight(tl))
    }

    @Test
    fun `손짓 뒤 기다리는 중에 진짜로 넘어져도 잡는다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(4000, 1f)
            hold(60, 3f) // 손짓
            hold(1000, 1f, gyro = 2f)
            hold(400, 1.2f, toHeightM = 0.15f); hold(60, 2.5f) // 넘어짐
            hold(4000, 1f)
        }

        assertEquals(2.5f, detectWithHeight(tl)!!, 0.01f)
    }

    @Test
    fun `10초 안에 취소하면 알리지 않는다`() {
        val timer = FallAlertTimer()
        timer.start(0)

        assertEquals(10, timer.secondsLeft(0))
        assertEquals(FallAlertTimer.Phase.COUNTDOWN, timer.tick(9_999))
        assertTrue(timer.cancel())
        assertEquals(FallAlertTimer.Phase.CANCELLED, timer.tick(20_000))
    }

    @Test
    fun `10초가 지나면 한 번만 보내라고 한다`() {
        val timer = FallAlertTimer()
        timer.start(1_000)

        assertEquals(1, timer.secondsLeft(10_500))
        assertEquals(FallAlertTimer.Phase.SEND, timer.tick(11_000))
        // 보낸 뒤에는 취소할 수 없고, 다시 SEND로 바뀌지 않는다
        assertFalse(timer.cancel())
        assertEquals(FallAlertTimer.Phase.SEND, timer.tick(12_000))
        assertEquals(0, timer.secondsLeft(12_000))
    }

    @Test
    fun `카운트다운 중에 다시 시작해도 처음부터 세지 않는다`() {
        val timer = FallAlertTimer()
        timer.start(0)
        timer.start(5_000)

        assertEquals(FallAlertTimer.Phase.SEND, timer.tick(10_000))
    }
}
