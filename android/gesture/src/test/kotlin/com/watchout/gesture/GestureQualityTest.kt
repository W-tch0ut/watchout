// GestureQuality 테스트 (#291): 등록 품질(시연 하나씩 빼고 맞히기·비슷한 제스처·광센서 흔들림)과
// DtwMatcher가 시작 자세·길이로 거르는지.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class GestureQualityTest {

    /** 손목을 [tiltDeg] 기울인 채 Y축으로 까딱하는 녹화의 동작 구간 */
    private fun flap(seed: Int, tiltDeg: Double = 0.0, ms: Long = 600, amp: Float = 5f): List<MotionFrame> {
        val samples = FakeMotion(seed = seed).tilted(tiltDeg).rest(600).flickMany(4 to amp, ms = ms).rest(800).samples
        return DtwMatcher.extractSegment(samples, WearingHand.LEFT)!!
    }

    /** 팔을 앞으로 뻗었다 돌아오기 (X축 가속도) — 다른 동작 */
    private fun push(seed: Int): List<MotionFrame> =
        DtwMatcher.extractSegment(FakeMotion(seed = seed).rest(600).flick(0, 8f).rest(800).samples, WearingHand.LEFT)!!

    private fun register(name: String, demos: List<List<MotionFrame>>) = DtwMatcher.register(
        "g-$name", name, CarCommand.APPROACH,
        demos.map { DtwMatcher.shape(it) },
        demos.map { MotionMeta.of(it) },
    )

    // ── DtwMatcher가 시작 자세·길이로 거르기 ──

    @Test
    fun `시연과 같은 손짓이라도 손목 자세가 많이 다르면 알아듣지 않는다`() {
        val g = register("부르기", (1..4).map { flap(it, tiltDeg = 0.0) })
        val sameTilt = flap(9, tiltDeg = 10.0)
        val onSide = flap(9, tiltDeg = 80.0) // 같은 까딱이지만 손목을 옆으로 눕힘

        assertTrue(g.hasMeta)
        assertNotNull(DtwMatcher.match(DtwMatcher.shape(sameTilt), listOf(g), meta = MotionMeta.of(sameTilt)))
        assertNull(DtwMatcher.match(DtwMatcher.shape(onSide), listOf(g), meta = MotionMeta.of(onSide)))
        // 개발자 로그에는 거리와 함께 까닭이 나온다
        assertTrue(DtwMatcher.explain(DtwMatcher.shape(onSide), listOf(g), meta = MotionMeta.of(onSide))!!.contains("자세"))
    }

    @Test
    fun `시연보다 훨씬 짧은 동작은 알아듣지 않는다`() {
        val g = register("부르기", (1..4).map { flap(it, ms = 900) })
        val quick = flap(9, ms = 250) // 같은 모양을 휙 짧게

        assertNull(DtwMatcher.match(DtwMatcher.shape(quick), listOf(g), meta = MotionMeta.of(quick)))
        // 길이를 안 보면(예전처럼) 모양은 비슷해서 알아듣던 동작이다
        assertNotNull(DtwMatcher.match(DtwMatcher.shape(quick), listOf(g)))
    }

    @Test
    fun `예전에 등록한 제스처(자세·길이 없음)는 자세가 달라도 그대로 알아듣는다`() {
        val old = DtwMatcher.register("g", "부르기", CarCommand.APPROACH, (1..4).map { DtwMatcher.shape(flap(it)) })
        val onSide = flap(9, tiltDeg = 80.0)

        assertFalse(old.hasMeta)
        assertNotNull(DtwMatcher.match(DtwMatcher.shape(onSide), listOf(old), meta = MotionMeta.of(onSide)))
    }

    @Test
    fun `약한 시연을 빼면 그 시연의 자세·길이도 같이 뺀다`() {
        val demos = (1..4).map { flap(it) } + listOf(flap(5, amp = 2f))
        val g = register("부르기", demos)

        assertEquals(g.templates.size, g.metas.size)
        assertEquals(4, g.templates.size)
    }

    @Test
    fun `자세·길이를 하나라도 모르면 확인 없이 등록한다`() {
        val demos = (1..3).map { flap(it) }
        val g = DtwMatcher.register(
            "g", "부르기", CarCommand.APPROACH,
            demos.map { DtwMatcher.shape(it) },
            listOf(MotionMeta.of(demos[0]), null, MotionMeta.of(demos[2])),
        )

        assertFalse(g.hasMeta)
    }

    // ── 등록 품질 ──

    @Test
    fun `고른 시연은 예상 인식이 높고 알릴 것이 없다`() {
        val demos = (1..5).map { flap(it) }
        val q = GestureQuality.check(demos.map { DtwMatcher.shape(it) }, demos.map { MotionMeta.of(it) }, emptyList())

        assertEquals(5, q.total)
        assertEquals(5, q.hits)
        assertFalse(q.low)
        assertEquals("예상 인식 5/5", q.summary)
    }

    @Test
    fun `시연이 셋보다 적으면 예상 인식은 아직 모른다`() {
        val demos = (1..2).map { flap(it) }
        val q = GestureQuality.check(demos.map { DtwMatcher.shape(it) }, demos.map { MotionMeta.of(it) }, emptyList())

        assertEquals(0, q.total)
        assertEquals("", q.summary)
        assertEquals(0, GestureQuality.check(listOf(DtwMatcher.shape(flap(1))), emptyList(), emptyList()).total)
    }

    @Test
    fun `이미 있는 제스처와 비슷하면 이름을 알려 주고 다른 동작이면 알리지 않는다`() {
        val beckon = register("부르기", (1..4).map { flap(it) })
        val again = (11..14).map { flap(it) } // 같은 까딱을 새 이름으로
        val pushes = (11..14).map { push(it) }

        val similar = GestureQuality.check(again.map { DtwMatcher.shape(it) }, again.map { MotionMeta.of(it) }, listOf(beckon))
        val different = GestureQuality.check(pushes.map { DtwMatcher.shape(it) }, pushes.map { MotionMeta.of(it) }, listOf(beckon))

        assertEquals(listOf("부르기"), similar.similar)
        assertTrue(similar.summary.contains("⚠ 비슷한 제스처: 부르기"))
        assertTrue(different.similar.isEmpty())
    }

    @Test
    fun `같은 까딱이라도 손목 자세가 다르면 비슷하다고 하지 않는다`() {
        val flat = register("부르기", (1..4).map { flap(it, tiltDeg = 0.0) })
        val side = (11..14).map { flap(it, tiltDeg = 80.0) }

        val q = GestureQuality.check(side.map { DtwMatcher.shape(it) }, side.map { MotionMeta.of(it) }, listOf(flat))

        assertTrue(q.similar.isEmpty())
    }

    @Test
    fun `광센서가 시연마다 흔들리면 워치를 조이라고 한다`() {
        val demos = (1..4).map { flap(it) }
        val ppg = listOf(4f, 10f, -7f, 1f)
        val shapes = demos.mapIndexed { i, f ->
            DtwMatcher.shape(f).also { s -> for (k in 0 until DtwMatcher.LENGTH) s[k * 7 + 6] = ppg[i] * kotlin.math.sin(k / 6f) }
        }

        val q = GestureQuality.check(shapes, demos.map { MotionMeta.of(it) }, emptyList())

        assertTrue(q.ppgNoisy)
        assertTrue(q.summary.contains("워치를 조여 주세요"))
    }

    @Test
    fun `예상 인식이 낮으면 더 하라고 한다`() {
        val q = RegQuality(hits = 2, total = 5, similar = emptyList(), ppgNoisy = false)

        assertTrue(q.low)
        assertEquals("예상 인식 2/5 · 같은 동작으로 더 해 주세요", q.summary)
    }
}
