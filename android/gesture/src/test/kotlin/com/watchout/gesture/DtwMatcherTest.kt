// DtwMatcher(내 제스처) 테스트: 등록·비교, 기준 거리 상한(가만히 있음), 화면 볼 때 넓히기(#141), 약한 동작 거르기.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import kotlin.random.Random

class DtwMatcherTest {

    /** 손목 까딱 [flaps]번 (Y축 자이로가 왔다 갔다) — "부르기" 같은 동작 */
    private fun beckon(flaps: Int, ms: Long = 300L * flaps, amp: Float = 5f, seed: Int = 0): List<SensorSample> =
        FakeMotion(seed = seed).rest(600).flickMany(4 to amp, ms = ms).let { motion ->
            // flickMany는 한 주기만 만들어서, 여러 번 까딱은 이어 붙인다
            repeat(flaps - 1) { motion.flickMany(4 to amp * (0.9f + 0.2f * Random(seed + it).nextFloat()), ms = ms / flaps) }
            motion.rest(800).samples
        }

    /** 팔을 앞으로 뻗었다 돌아오기 (X축 가속도) — 다른 동작 */
    private fun push(seed: Int = 0) = FakeMotion(seed = seed).rest(600).flick(0, 8f).rest(800).samples

    private fun shapeOf(samples: List<SensorSample>) =
        DtwMatcher.shape(DtwMatcher.extractSegment(samples, WearingHand.LEFT)!!)

    @Test
    fun `녹화에서 동작 구간을 찾는다`() {
        val seg = DtwMatcher.extractSegment(push(), WearingHand.LEFT)

        assertNotNull(seg)
        assertTrue(seg!!.size in 10..60, "구간 길이: ${seg.size}")
        assertNull(DtwMatcher.extractSegment(FakeMotion().rest(2500).samples, WearingHand.LEFT))
    }

    @Test
    fun `모양은 항상 같은 길이다`() {
        assertEquals(DtwMatcher.LENGTH * DtwMatcher.CHANNELS, shapeOf(push()).size)
        assertEquals(DtwMatcher.LENGTH * DtwMatcher.CHANNELS, shapeOf(beckon(3)).size)
    }

    @Test
    fun `같은 모양끼리 거리는 0이고 다른 동작은 멀다`() {
        val a = shapeOf(beckon(3))

        assertEquals(0f, DtwMatcher.distance(a, a), 1e-6f)
        assertTrue(DtwMatcher.distance(a, shapeOf(push())) > DtwMatcher.distance(a, shapeOf(beckon(3, seed = 5))))
    }

    @Test
    fun `등록한 제스처를 알아듣고 다른 동작은 무시한다`() {
        val beckonGesture = DtwMatcher.register(
            "g1", "부르기", CarCommand.APPROACH,
            (1..5).map { shapeOf(beckon(3, seed = it)) },
        )

        val hit = DtwMatcher.match(shapeOf(beckon(3, seed = 42)), listOf(beckonGesture))
        assertEquals("부르기", hit?.gesture?.name)
        assertEquals(CarCommand.APPROACH, hit?.gesture?.command)

        assertNull(DtwMatcher.match(shapeOf(push(seed = 7)), listOf(beckonGesture)))
    }

    @Test
    fun `제스처가 여러 개면 더 닮은 쪽을 고른다`() {
        val beckonGesture = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, (1..4).map { shapeOf(beckon(3, seed = it)) })
        val pushGesture = DtwMatcher.register("g2", "밀기", CarCommand.STOP, (1..4).map { shapeOf(push(seed = it)) })
        val all = listOf(beckonGesture, pushGesture)

        assertEquals("밀기", DtwMatcher.match(shapeOf(push(seed = 99)), all)?.gesture?.name)
        assertEquals("부르기", DtwMatcher.match(shapeOf(beckon(3, seed = 99)), all)?.gesture?.name)
    }

    @Test
    fun `조금 빠르거나 느리게 해도 알아듣는다 (DTW)`() {
        val g = DtwMatcher.register("g1", "밀기", CarCommand.STOP, (1..4).map { shapeOf(push(seed = it)) })
        val slower = FakeMotion(seed = 77).rest(600).flick(0, 8f, ms = 520).rest(800).samples

        assertNotNull(DtwMatcher.match(shapeOf(slower), listOf(g)))
    }

    @Test
    fun `시연보다 훨씬 약한 움직임(타자 치기 등)은 기준 거리가 넓어도 무시한다`() {
        val templates = (1..5).map { shapeOf(beckon(3, seed = it)) }
        // 예전 방식처럼 기준 거리가 지나치게 넓게 저장된 제스처 (실제 워치에서 생긴 문제)
        val loose = CustomGesture("g1", "부르기", CarCommand.APPROACH, templates, threshold = 100f)
        // 같은 리듬이지만 아주 약한 손목 움직임 (시연 모양을 0.2배로 줄임)
        val typing = shapeOf(beckon(3, seed = 9)).map { it * 0.2f }.toFloatArray()

        assertNull(DtwMatcher.match(typing, listOf(loose)))
        assertNotNull(DtwMatcher.match(shapeOf(beckon(3, seed = 42)), listOf(loose))) // 제대로 하면 여전히 인식
    }

    @Test
    fun `기준 거리는 가만히 있음까지 거리보다 확실히 작다`() {
        val templates = (1..5).map { shapeOf(beckon(3, seed = it)) }
        val g = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, templates)
        val loose = g.copy(threshold = 100f)
        val minStill = templates.minOf { DtwMatcher.stillDistance(it) }

        assertTrue(g.threshold <= DtwMatcher.STILL_RATIO * minStill + 1e-4f)
        assertTrue(DtwMatcher.effectiveThreshold(loose) <= DtwMatcher.STILL_RATIO * minStill + 1e-4f)
        // "전혀 안 움직임"은 어떤 경우에도 기준 밖
        assertTrue(DtwMatcher.distance(FloatArray(DtwMatcher.LENGTH * DtwMatcher.CHANNELS), templates[0]) > DtwMatcher.effectiveThreshold(loose))
    }

    @Test
    fun `가장 가까운 제스처와 거리를 설명한다 (기준 맞추기용)`() {
        val templates = (1..5).map { shapeOf(beckon(3, seed = it)) }
        val g = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, templates)

        assertTrue(DtwMatcher.explain(shapeOf(beckon(3, seed = 42)), listOf(g))!!.endsWith("✓"))
        assertEquals("부르기 약함", DtwMatcher.explain(templates[0].map { it * 0.2f }.toFloatArray(), listOf(g)))
        assertNull(DtwMatcher.explain(templates[0], emptyList()))
        // 제스처가 여럿이면 모두, 가까운 순서로
        val other = DtwMatcher.register("g2", "밀기", CarCommand.FORWARD, (1..3).map { shapeOf(push(it)) })
        val both = DtwMatcher.explain(shapeOf(beckon(3, seed = 42)), listOf(other, g))!!
        assertTrue(both.startsWith("부르기 ") && both.contains(" · 밀기 "), both)
    }

    @Test
    fun `기준 거리는 최솟값 아래로 내려가지 않는다`() {
        val s = shapeOf(push())
        val g = DtwMatcher.register("g", "같은 것만", CarCommand.STOP, listOf(s, s.copyOf()))

        assertTrue(g.threshold >= 0.6f)
    }

    @Test
    fun `광센서 없이 등록한 제스처는 광센서 값을 빼고 비교한다`() {
        fun withPpg(v: Float) = shapeOf(beckon(3, seed = 1)).also { s -> for (k in 0 until DtwMatcher.LENGTH) s[k * 7 + 6] = v }
        val g = DtwMatcher.register("g", "부르기", CarCommand.APPROACH, (1..3).map { withPpg(0f) })
        val live = withPpg(10f)

        assertFalse(DtwMatcher.hasPpg(g.templates[0]))
        assertTrue(DtwMatcher.hasPpg(live))
        // 광센서가 10만큼 달라도 광센서 없는 동작과 같은 거리
        assertEquals(DtwMatcher.nearest(withPpg(0f), g), DtwMatcher.nearest(live, g), 1e-5f)
        assertNotNull(DtwMatcher.match(live, listOf(g)))
        // 광센서를 넣어 등록한 제스처는 광센서도 비교한다
        val withFinger = DtwMatcher.register("f", "손가락", CarCommand.STOP, (1..3).map { withPpg(2f) })
        assertTrue(DtwMatcher.nearest(live, withFinger) > 7f)
    }

    @Test
    fun `광센서가 시연마다 들쭉날쭉한 제스처는 광센서를 빼고 비교한다`() {
        // 같은 손목 동작에 광센서만 시연마다 크게 다르다 (2026-12-15 R935N "가져와": 광센서 4~10)
        fun demo(seed: Int, ppg: Float) =
            shapeOf(beckon(3, seed = seed)).also { s -> for (k in 0 until DtwMatcher.LENGTH) s[k * 7 + 6] = ppg * kotlin.math.sin(k / 6f) }
        val noisy = listOf(demo(1, 4f), demo(2, 10f), demo(3, -7f), demo(4, 1f))
        val steady = listOf(demo(1, 3f), demo(2, 3f), demo(3, 3f), demo(4, 3f)) // 손가락 제스처처럼 광센서가 고름

        assertFalse(DtwMatcher.ppgHelps(noisy))
        assertTrue(DtwMatcher.ppgHelps(steady))
        val g = DtwMatcher.register("g", "가져와", CarCommand.GRAB_REMOTE, noisy)
        assertFalse(g.usePpg)
        // 광센서가 크게 달라도 손목 동작이 같으면 알아듣는다
        assertNotNull(DtwMatcher.match(demo(5, -9f), listOf(g)))
    }

    @Test
    fun `훨씬 약한 시연 하나는 빼고 등록해 기준이 좁아지지 않는다`() {
        val strong = (1..5).map { shapeOf(beckon(3, seed = it)) }
        val weak = shapeOf(beckon(3, amp = 2f, seed = 9))
        val all = listOf(weak) + strong

        assertEquals(setOf(0), DtwMatcher.weakDemos(all))
        val g = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, all)
        assertEquals(5, g.templates.size)
        assertEquals(DtwMatcher.register("g2", "부르기", CarCommand.APPROACH, strong).threshold, g.threshold, 1e-4f)
    }

    @Test
    fun `비슷한 세기의 시연은 하나도 빼지 않는다`() {
        val demos = (1..5).map { shapeOf(beckon(3, amp = 4f + it * 0.4f, seed = it)) }
        assertTrue(DtwMatcher.weakDemos(demos).isEmpty())
    }

    @Test
    fun `시연이 둘이면 약한지 따지지 않는다`() {
        val two = listOf(shapeOf(beckon(3, amp = 2f, seed = 1)), shapeOf(beckon(3, seed = 2)))
        assertTrue(DtwMatcher.weakDemos(two).isEmpty())
        assertEquals(2, DtwMatcher.register("g", "부르기", CarCommand.APPROACH, two).templates.size)
    }

    @Test
    fun `등록 중 새 시연이 앞 시연보다 훨씬 약하면 다시 하라고 한다`() {
        val earlier = (1..2).map { shapeOf(beckon(3, seed = it)) }
        assertTrue(DtwMatcher.isWeakDemo(shapeOf(beckon(3, amp = 2f, seed = 7)), earlier))
        assertFalse(DtwMatcher.isWeakDemo(shapeOf(beckon(3, seed = 7)), earlier))
        // 앞 시연이 하나뿐이면 아직 모른다
        assertFalse(DtwMatcher.isWeakDemo(shapeOf(beckon(3, amp = 2f, seed = 7)), earlier.take(1)))
    }

    @Test
    fun `화면을 볼 때만 비교하면 기준을 넓혀 아깝게 빠지던 동작도 알아듣는다`() {
        val templates = (1..5).map { shapeOf(beckon(3, seed = it)) }
        val g = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, templates)
        val shape = shapeOf(beckon(3, seed = 42))
        val d = templates.minOf { DtwMatcher.distance(shape, it) }
        // 이 동작이 기준보다 20% 멀게 기준을 좁힌다
        val tight = g.copy(threshold = d / 1.2f)

        assertNull(DtwMatcher.match(shape, listOf(tight)))
        assertNotNull(DtwMatcher.match(shape, listOf(tight), slack = DtwMatcher.SCREEN_ON_SLACK))
    }

    @Test
    fun `기준을 넓혀도 가만히 있음까지 거리보다는 가깝다`() {
        val templates = (1..5).map { shapeOf(beckon(3, seed = it)) }
        val g = DtwMatcher.register("g1", "부르기", CarCommand.APPROACH, templates)
        val stillLimit = DtwMatcher.SLACK_STILL_LIMIT * templates.minOf { DtwMatcher.stillDistance(it) }

        assertTrue(DtwMatcher.effectiveThreshold(g, slack = 100f) <= stillLimit + 1e-4f)
    }
}
