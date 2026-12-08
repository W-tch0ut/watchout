// 심박 광센서(PPG)를 "내 제스처"에 넣은 부분 테스트: Ppg 풀기, 7채널 모양, 6채널(예전) 모양과 비교, 안 잡힌 이유.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import kotlin.math.PI
import kotlin.math.sin

/** 심박 광센서(PPG)를 제스처 인식에 넣은 부분 */
class PpgGestureTest {

    /** 손목 까딱 동작. [fingerPpg]만큼 동작 중에 광센서 값이 올랐다 내려간다 (손가락을 오므리면 힘줄이 혈관을 누른다) */
    private fun beckon(fingerPpg: Float, seed: Int): List<SensorSample> {
        val motion = FakeMotion(seed = seed).rest(600).flickMany(4 to 5f, ms = 900).rest(800).samples
        return motion.map { s ->
            val t = s.timestampMs - motion.first().timestampMs
            val bump = if (t in 600..1500) fingerPpg * sin(PI * (t - 600) / 900).toFloat() else 0f
            s.copy(ppg = BASE + bump)
        }
    }

    private fun shapeOf(samples: List<SensorSample>) =
        DtwMatcher.shape(DtwMatcher.extractSegment(samples, WearingHand.LEFT)!!)

    @Test
    fun `삼성 심박 원시 값은 float 비트에 든 정수로 푼다`() {
        val values = FloatArray(16)
        values[Ppg.CHANNEL] = Float.fromBits(123_456)
        assertEquals(123_456f, Ppg.decode(values))

        values[Ppg.CHANNEL] = Float.fromBits(Ppg.EMPTY) // "값 없음"
        assertNull(Ppg.decode(values))
        assertNull(Ppg.decode(FloatArray(1)))
    }

    @Test
    fun `동작 중 광센서가 변한 만큼이 모양에 들어간다`() {
        val withFingers = shapeOf(beckon(fingerPpg = 9000f, seed = 1))
        val wristOnly = shapeOf(beckon(fingerPpg = 0f, seed = 1))

        assertTrue(DtwMatcher.peakPpg(withFingers) > 2f, "손가락 까딱: ${DtwMatcher.peakPpg(withFingers)}")
        assertTrue(DtwMatcher.peakPpg(wristOnly) < 0.5f, "손목만: ${DtwMatcher.peakPpg(wristOnly)}")
    }

    @Test
    fun `손목 움직임이 같아도 손가락(광센서)이 다르면 더 멀다`() {
        val registered = (1..5).map { shapeOf(beckon(fingerPpg = 9000f, seed = it)) }
        val same = shapeOf(beckon(fingerPpg = 9000f, seed = 42))
        val noFingers = shapeOf(beckon(fingerPpg = 0f, seed = 42))

        val dSame = registered.minOf { DtwMatcher.distance(same, it) }
        val dNoFingers = registered.minOf { DtwMatcher.distance(noFingers, it) }
        assertTrue(dNoFingers > dSame + 1f, "같은 동작 $dSame, 손가락 없음 $dNoFingers")
    }

    @Test
    fun `기본 설정에서는 손가락만 까딱한 것은 잡지 않는다 (PPG로 자르기 꺼짐)`() {
        assertEquals(0, stillWrist(8000, 400f, fingerAtMs = 5000, finger = 6000f).let { s -> MotionSegmenter().let { seg -> s.mapNotNull { seg.onSample(it) } } }.size)
    }

    @Test
    fun `광센서 없이 등록한 예전(6채널) 제스처도 계속 알아듣는다`() {
        val old = (1..5).map { seed -> shapeOf(beckon(0f, seed)).toSixChannels() }
        val gesture = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, old)

        val hit = DtwMatcher.match(shapeOf(beckon(fingerPpg = 9000f, seed = 42)), listOf(gesture))
        assertEquals("부르기", hit?.gesture?.name)
    }

    @Test
    fun `광센서 값이 없으면(NaN) 0으로 넣는다`() {
        val shape = shapeOf(beckon(0f, seed = 3).map { it.copy(ppg = Float.NaN) })
        assertEquals(0f, DtwMatcher.peakPpg(shape))
    }

    /** 손목은 가만히, 맥박만 뛰는 광센서 값 (20ms 간격, 1.2Hz). [fingerAtMs]에 손가락을 까딱하면 [finger]만큼 0.5초 올랐다 내려간다 */
    private fun stillWrist(ms: Long, pulseAmp: Float, fingerAtMs: Long? = null, finger: Float = 0f) =
        (0 until ms step 20).map { t ->
            val pulse = pulseAmp * sin(2 * PI * 1.2 * t / 1000).toFloat()
            val bump = fingerAtMs?.let { if (t in it..it + 500) finger * sin(PI * (t - it) / 500).toFloat() else 0f } ?: 0f
            SensorSample(t, 0f, 0f, 9.81f, 0f, 0f, 0f, ppg = BASE + pulse + bump)
        }

    private fun segments(samples: List<SensorSample>): List<List<MotionFrame>> {
        val seg = MotionSegmenter(PPG_ON)
        return samples.mapNotNull { seg.onSample(it) }
    }

    @Test
    fun `손목은 가만히 두고 손가락만 까딱해도 동작으로 잡는다`() {
        val found = segments(stillWrist(8000, pulseAmp = 400f, fingerAtMs = 5000, finger = 6000f))

        assertEquals(1, found.size)
        val peak = found.single().maxOf { kotlin.math.abs(it.ppg) }
        assertTrue(peak > 4000f, "광센서 변화: $peak")
    }

    @Test
    fun `맥박만 뛰면(크게 뛰어도) 동작으로 잡지 않는다`() {
        assertEquals(0, segments(stillWrist(15_000, pulseAmp = 400f)).size)
        assertEquals(0, segments(stillWrist(15_000, pulseAmp = 2000f)).size)
    }

    @Test
    fun `광센서가 없으면 손가락 동작은 못 잡는다 (예전과 같음)`() {
        val noPpg = stillWrist(8000, 400f, fingerAtMs = 5000, finger = 6000f).map { it.copy(ppg = Float.NaN) }
        assertEquals(0, segments(noPpg).size)
    }

    @Test
    fun `등록 녹화에서 손가락만 까딱한 구간을 찾는다`() {
        // 등록 녹화는 2.5초뿐이라, 카운트다운 3초 동안 값(warmup)으로 맥박 크기를 먼저 잰다
        val all = stillWrist(5500, 400f, fingerAtMs = 3800, finger = 6000f)
        val warmup = all.filter { it.timestampMs < 3000 }
        val recording = all.filter { it.timestampMs >= 3000 }

        val seg = DtwMatcher.extractSegment(recording, WearingHand.LEFT, warmup, PPG_ON)
        assertTrue(seg != null && DtwMatcher.peakPpg(DtwMatcher.shape(seg)) > 1f)
        // warmup 없이 2.5초 녹화만으로는 맥박 크기를 못 재서 못 잡는다
        assertNull(DtwMatcher.extractSegment(recording, WearingHand.LEFT, config = PPG_ON))
    }

    @Test
    fun `실제 문제 - 손짓 뒤 PPG 수준이 달라진 채 머물러도 동작은 끝난다`() {
        // 손을 들면 혈류가 바뀌어 PPG가 8000 올라간 채로 있다. 예전에는 이것 때문에 "2초 넘게 움직임"으로 버려졌다
        val motion = FakeMotion(seed = 1).rest(3000).flickMany(4 to 5f, ms = 600).rest(1500).samples
        val start = motion.first().timestampMs
        val shifted = motion.map { s ->
            val t = s.timestampMs - start
            val level = if (t >= 3000) 8000f * minOf(1f, (t - 3000) / 300f) else 0f
            s.copy(ppg = BASE + level)
        }

        assertTrue(DtwMatcher.extractSegment(shifted, WearingHand.LEFT, config = PPG_ON) != null)
    }

    @Test
    fun `동작이 안 잡히면 이유를 숫자로 알려준다`() {
        val tiny = FakeMotion().rest(2500).samples.map { it.copy(ppg = BASE) }
        val why = DtwMatcher.whyNoSegment(tiny, WearingHand.LEFT, warmup = stillWrist(3000, 400f).map { it.copy(timestampMs = it.timestampMs - 4000) }, config = PPG_ON)

        assertTrue(why.startsWith("회전 0.") && "/1.5" in why, why) // 가짜 데이터에도 작은 떨림이 있다
        assertTrue("광 " in why && "광 없음" !in why, why)
    }

    private fun FloatArray.toSixChannels(): FloatArray {
        val c = DtwMatcher.channelsOf(this)
        return FloatArray(DtwMatcher.LENGTH * 6) { i -> this[(i / 6) * c + i % 6] }
    }

    private companion object {
        const val BASE = 50_000f

        /** PPG로 동작을 자르는 기능은 기본으로 꺼져 있어서, 그 기능 테스트는 켜고 한다 */
        val PPG_ON = SegmenterConfig(ppgSegmenting = true)
    }
}
