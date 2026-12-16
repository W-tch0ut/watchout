// GestureFit·MotionMeta 테스트 (#291): 시작 자세(중력 방향)와 길이로 "이 제스처일 리 없는" 동작 거르기.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class GestureFitTest {

    /** 손목을 [tiltDeg] 기울인 채 Y축으로 까딱 (길이 [ms]) */
    private fun flap(tiltDeg: Double = 0.0, ms: Long = 600, seed: Int = 1): List<MotionFrame> {
        val samples = FakeMotion(seed = seed).tilted(tiltDeg).rest(600).flickMany(4 to 5f, ms = ms).rest(800).samples
        return DtwMatcher.extractSegment(samples, WearingHand.LEFT)!!
    }

    private fun meta(x: Float, y: Float, z: Float, ms: Long = 500): MotionMeta {
        val n = kotlin.math.sqrt(x * x + y * y + z * z)
        return MotionMeta(x / n, y / n, z / n, ms)
    }

    private fun gesture(vararg metas: MotionMeta) = CustomGesture(
        "g", "부르기", CarCommand.APPROACH,
        templates = metas.map { FloatArray(DtwMatcher.LENGTH * DtwMatcher.CHANNELS) },
        threshold = 1f,
        metas = metas.toList(),
    )

    @Test
    fun `동작 구간에서 시작할 때 중력 방향과 길이를 꺼낸다`() {
        val flat = MotionMeta.of(flap(tiltDeg = 0.0))!!
        val side = MotionMeta.of(flap(tiltDeg = 90.0))!!

        assertEquals(1f, flat.downZ, 0.05f) // 화면이 하늘: 중력이 Z축
        assertEquals(1f, side.downY, 0.05f) // 90° 기울임: 중력이 Y축
        assertEquals(90f, GestureFit.angleDeg(flat, side), 3f)
        assertTrue(flat.durationMs in 400..900, "길이 ${flat.durationMs}")
    }

    @Test
    fun `중력을 모르는 프레임은 자세·길이를 모른다`() {
        val frames = List(10) { MotionFrame(it * 20L, 1f, 0f, 0f, 2f, 0f, 0f) }

        assertNull(MotionMeta.of(frames))
        assertNull(MotionMeta.of(frames.take(1)))
    }

    @Test
    fun `자세 허용 각도는 시연이 고르면 최솟값, 들쭉날쭉하면 넓어지되 최댓값을 넘지 않는다`() {
        val same = listOf(meta(0f, 0f, 1f), meta(0f, 0.05f, 1f), meta(0.05f, 0f, 1f))
        val spread = listOf(meta(0f, 0f, 1f), meta(0f, 0.5f, 1f), meta(0f, -0.5f, 1f)) // 서로 약 27°
        val wild = listOf(meta(0f, 0f, 1f), meta(0f, 1f, 0f), meta(1f, 0f, 0f)) // 서로 90°

        assertEquals(GestureFit.POSTURE_MIN_DEG, GestureFit.postureLimitDeg(same), 0.01f)
        assertEquals(26.6f * GestureFit.POSTURE_FACTOR, GestureFit.postureLimitDeg(spread), 1f)
        assertEquals(GestureFit.POSTURE_MAX_DEG, GestureFit.postureLimitDeg(wild), 0.01f)
    }

    @Test
    fun `길이 범위는 가장 짧은 시연과 가장 긴 시연에 여유를 둔다`() {
        val r = GestureFit.durationRange(listOf(meta(0f, 0f, 1f, 500), meta(0f, 0f, 1f, 800)))

        assertEquals(500 * 0.6 - 100, r.first.toDouble(), 1.0)
        assertEquals(800 * 1.7 + 100, r.last.toDouble(), 1.0)
    }

    @Test
    fun `자세가 많이 다르거나 길이가 많이 다르면 안 맞는 까닭을 말한다`() {
        val g = gesture(meta(0f, 0f, 1f, 600), meta(0f, 0.05f, 1f, 700), meta(0.05f, 0f, 1f, 650))

        assertNull(GestureFit.misfit(meta(0f, 0.3f, 1f, 650), g)) // 약 17° 기울어짐은 같은 자세
        assertTrue(GestureFit.misfit(meta(0f, 1f, 0f, 650), g)!!.startsWith("자세 87°")) // 가장 가까운 시연과 87°
        assertTrue(GestureFit.misfit(meta(0f, 0f, 1f, 100), g)!!.startsWith("길이 0.1초"))
        assertTrue(GestureFit.misfit(meta(0f, 0f, 1f, 2000), g)!!.startsWith("길이 2.0초"))
    }

    @Test
    fun `자세·길이를 모르면(예전 제스처·새 동작 모름) 확인하지 않는다`() {
        val old = CustomGesture("g", "부르기", CarCommand.APPROACH, listOf(FloatArray(280), FloatArray(280)), 1f)

        assertNull(GestureFit.misfit(meta(0f, 1f, 0f), old))
        assertNull(GestureFit.misfit(null, gesture(meta(0f, 0f, 1f), meta(0f, 0f, 1f))))
        assertNotNull(GestureFit.describe(old))
    }
}
