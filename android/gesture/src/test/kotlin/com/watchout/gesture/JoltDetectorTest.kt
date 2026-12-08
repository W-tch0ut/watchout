// JoltDetector(보러 오기) 테스트: 충격 + 가만히, 충격 + 기압계 큰 변화, 손목 방향 25°, 착용·쿨다운 (#141).
package com.watchout.gesture

import com.watchout.gesture.JoltDetector.Reason
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class JoltDetectorTest {

    /**
     * 가속도 크기·자이로 크기를 정하는 가짜 샘플, 20ms 간격. 가속도는 Z축에 몰아 넣고,
     * [tilted]면 X축에 넣는다 (손목이 90° 돌아간 자세 = 넘어진 뒤)
     */
    private class Timeline {
        var t = 0L
        val samples = mutableListOf<SensorSample>()
        fun hold(ms: Long, accelG: Float, gyro: Float = 0f, tilted: Boolean = false) {
            val end = t + ms
            while (t < end) {
                val a = accelG * 9.81f
                samples += if (tilted) SensorSample(t, a, 0f, 0f, gyro, 0f, 0f) else SensorSample(t, 0f, 0f, a, gyro, 0f, 0f)
                t += 20
            }
        }
    }

    /** (시각, 결과) 목록 */
    private fun jolts(tl: Timeline, d: JoltDetector = JoltDetector()) =
        tl.samples.mapNotNull { s -> d.onSample(s)?.let { s.timestampMs to it } }

    // ── 충격 + 가만히 ──

    @Test
    fun `넘어진 뒤 15초 가만히 있으면 보러 온다`() {
        // 충격(2.4g) → 2초 동안 버둥(1rad/s) → 15초 가만히
        val tl = Timeline().apply {
            hold(1000, 1f, gyro = 0.5f); hold(60, 2.4f, gyro = 3f); hold(1940, 1f, gyro = 1f, tilted = true); hold(15_100, 1f, tilted = true)
        }

        val found = jolts(tl)
        assertEquals(1, found.size)
        val (at, jolt) = found.single()
        assertEquals(Reason.STILL, jolt.reason)
        assertEquals(2.4f, jolt.impactG, 0.01f)
        assertTrue(at >= 1040 + 17_000) // 마지막 충격 샘플 + 2초 + 15초
    }

    @Test
    fun `15초가 차기 전에 움직이면 오지 않는다 (타자 치다 팔 내려놓기)`() {
        val tl = Timeline().apply { hold(1000, 1f); hold(60, 2.1f); hold(10_000, 1f); hold(200, 1f, gyro = 0.5f); hold(10_000, 1f, gyro = 0.3f) }

        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(tl))
    }

    @Test
    fun `충격만 세면(8g) 혼자서는 부르지 않는다`() {
        val tl = Timeline().apply { hold(1000, 1f, gyro = 1f); hold(40, 8f, gyro = 4f); hold(20_000, 1f, gyro = 1f) }

        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(tl))
    }

    @Test
    fun `가만히 있다가 다시 부딪히면 마지막 충격부터 다시 센다`() {
        // 첫 충격 3g → 10초 가만히 → 두 번째 충격 1.8g → 17초 가만히
        val tl = Timeline().apply {
            hold(1600, 1f); hold(40, 3f); hold(10_000, 1f, tilted = true); hold(40, 1.8f, tilted = true); hold(17_100, 1f, tilted = true)
        }

        val found = jolts(tl)
        assertEquals(1, found.size)
        assertTrue(found.single().first >= 11_660 + 17_000) // 두 번째 충격의 마지막 샘플 + 17초
        assertEquals(3f, found.single().second.impactG, 0.01f) // 같은 일의 가장 큰 충격
    }

    @Test
    fun `워치를 벗어 놓았으면 오지 않는다`() {
        val d = JoltDetector().apply { worn = false }
        val tl = Timeline().apply { hold(1000, 1f); hold(40, 2.5f); hold(20_000, 1f) }

        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(tl, d))
    }

    @Test
    fun `기다리는 중에 워치를 벗으면 그 충격은 잊는다`() {
        val d = JoltDetector()
        val tl = Timeline().apply { hold(1000, 1f); hold(40, 2.5f); hold(5000, 1f) }
        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(tl, d))
        d.worn = false
        d.onSample(SensorSample(tl.t, 0f, 0f, 9.81f, 0f, 0f, 0f))
        d.worn = true
        val rest = Timeline().apply { t = tl.t + 20; hold(15_000, 1f) }

        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(rest, d))
    }

    @Test
    fun `한 번 부르면 5분 동안은 다시 부르지 않는다`() {
        val d = JoltDetector()
        fun fallAt(start: Long) = Timeline().apply { t = start; hold(1600, 1f); hold(40, 2.5f); hold(17_500, 1f, tilted = true) }

        assertEquals(1, jolts(fallAt(0), d).size)
        assertEquals(0, jolts(fallAt(120_000), d).size) // 2분 뒤 → 무시
        assertEquals(1, jolts(fallAt(320_000), d).size) // 5분 지나서 → 다시 부른다
    }

    @Test
    fun `게임하다 키를 세게 치고 15초 가만히 있어도 손목 방향이 그대로면 오지 않는다`() {
        // 2026-12-07 시험 워치: 게임 중 1.6g 뒤 손목이 가만히 있어 "보러 오기"가 울렸다
        val tl = Timeline().apply { hold(2000, 1f); hold(40, 1.7f); hold(18_000, 1f) }

        assertEquals(emptyList<Pair<Long, JoltDetector.Jolt>>(), jolts(tl))
    }

    @Test
    fun `손목 방향을 조금만 바꿨으면(20도) 오지 않는다`() {
        val d = JoltDetector()
        val tl = Timeline().apply { hold(2000, 1f); hold(40, 2f) }
        val out = tl.samples.mapNotNull { d.onSample(it) }.toMutableList()
        // 20° 기울인 채로 18초 가만히
        val a = 9.81f
        var t = tl.t
        while (t < tl.t + 18_000) {
            d.onSample(SensorSample(t, a * 0.342f, 0f, a * 0.940f, 0f, 0f, 0f))?.let { out += it }
            t += 20
        }

        assertEquals(emptyList<JoltDetector.Jolt>(), out)
    }

    // ── 충격 + 기압계 큰 변화 ──

    private fun joltsWithHeight(tl: BaroTimeline): List<JoltDetector.Jolt> {
        val h = HeightTracker()
        val d = JoltDetector(height = h)
        return tl.run(h) { d.onSample(it) }
    }

    @Test
    fun `넘어진 뒤 움직여도 0_6m 넘게 내려가 있으면 보러 온다`() {
        // 0.8m에서 12초 → 넘어짐(1초에 0.1m, 2.2g) → 바닥에서 계속 움직임
        val tl = BaroTimeline(0.8f).apply {
            hold(12_000, 1f); hold(1000, 1.1f, toHeightM = 0.1f); hold(60, 2.2f)
            hold(21_000, 1f, gyro = 1f, tilted = true)
        }

        val found = joltsWithHeight(tl)
        assertEquals(1, found.size)
        assertEquals(Reason.DROP, found.single().reason)
    }

    @Test
    fun `소파에 앉기(0_4m 내려감)는 움직이고 있으면 오지 않는다`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(12_000, 1f); hold(500, 1.1f, toHeightM = 0.4f); hold(60, 1.9f)
            hold(21_000, 1f, gyro = 0.5f)
        }

        assertEquals(emptyList<JoltDetector.Jolt>(), joltsWithHeight(tl))
    }

    @Test
    fun `충격 순간 기압이 튀어도 앞뒤 2초를 빼서 속지 않는다`() {
        // 책상 치기: 높이는 그대로인데 충격 순간 1초 동안 0.4m 아래처럼 보임
        val tl = BaroTimeline(0.8f).apply {
            hold(12_000, 1f); hold(60, 3f); hold(1000, 1f, toHeightM = 0.4f, gyro = 0.5f)
            hold(100, 1f, toHeightM = 0.8f, gyro = 0.5f); hold(21_000, 1f, gyro = 0.5f)
        }

        assertEquals(emptyList<JoltDetector.Jolt>(), joltsWithHeight(tl))
    }

    @Test
    fun `기압계로 0_6m 넘게 내려가도 손목 방향이 그대로면 오지 않는다 (기압이 떠돈 것)`() {
        val tl = BaroTimeline(0.8f).apply {
            hold(12_000, 1f); hold(1000, 1.1f, toHeightM = 0.1f); hold(60, 2.2f)
            hold(21_000, 1f, gyro = 1f)
        }

        assertEquals(emptyList<JoltDetector.Jolt>(), joltsWithHeight(tl))
    }

    // ── 학습한 낙상 모델이 부를 때 (#163) ──

    @Test
    fun `모델이 부르면 보러 오고 5분 동안은 다시 부르지 않는다`() {
        val d = JoltDetector()
        assertEquals(JoltDetector.Jolt(3f, Reason.MODEL), d.fromModel(10_000, 3f))
        assertEquals(null, d.fromModel(200_000, 3f))
        assertEquals(Reason.MODEL, d.fromModel(320_000, 2f)?.reason)
    }

    @Test
    fun `워치를 벗었으면 모델이 불러도 오지 않는다`() {
        val d = JoltDetector()
        d.worn = false
        assertEquals(null, d.fromModel(10_000, 3f))
    }
}
