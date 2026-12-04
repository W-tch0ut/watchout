package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

class WristTwistDetectorTest {

    /**
     * 50Hz로 한 축(또는 여러 축)을 반 바퀴씩 돌린다. 반 바퀴 i는 [amps]\[i] 크기의 사인 반 파형이고
     * 방향이 번갈아 바뀌며, 하나에 [halfMs]씩 걸린다. 끝에 멈춘 샘플을 하나 넣어 마지막 반 바퀴를 끝낸다.
     * @return "두 번 돌리기"를 알아챈 횟수
     */
    private fun twist(
        detector: WristTwistDetector,
        amps: List<Float>,
        halfMs: Long = 150,
        axes: FloatArray = floatArrayOf(0f, 1f, 0f),
        startMs: Long = 0,
    ): Int {
        var hits = 0
        var t = 0L
        val total = amps.size * halfMs
        while (t < total) {
            val i = (t / halfMs).toInt()
            val w = amps[i] * abs(sin(PI * (t % halfMs) / halfMs).toFloat()) * (if (i % 2 == 0) 1f else -1f)
            if (detector.onSample(SensorSample(startMs + t, 0f, 0f, 9.81f, w * axes[0], w * axes[1], w * axes[2]))) hits++
            t += 10
        }
        if (detector.onSample(SensorSample(startMs + t, 0f, 0f, 9.81f, 0f, 0f, 0f))) hits++
        return hits
    }

    @Test
    fun `세게 빠르게 두 번 비틀면 한 번 알아챈다`() {
        assertEquals(1, twist(WristTwistDetector(), listOf(25f, 25f, 25f, 25f)))
    }

    @Test
    fun `돌아오는 쪽이 약해도 평균이 15를 넘으면 알아챈다`() {
        // 2026-12-04 실측과 비슷한 모양: 19.3, 15.6, 17.8, 10.9
        assertEquals(1, twist(WristTwistDetector(), listOf(19.3f, 15.6f, 17.8f, 10.9f)))
    }

    @Test
    fun `느슨하게 비틀면 평균이 모자라서 아니다`() {
        assertEquals(0, twist(WristTwistDetector(), listOf(14f, 12f, 18f, 8f)))
        assertEquals(0, twist(WristTwistDetector(), listOf(10f, 10f, 10f, 10f)))
    }

    @Test
    fun `중간에 7rad_s도 안 되는 반 바퀴가 끼면 아니다`() {
        assertEquals(0, twist(WristTwistDetector(), listOf(25f, 25f, 5f, 25f, 25f)))
    }

    @Test
    fun `한 번만 비틀면 아니다`() {
        assertEquals(0, twist(WristTwistDetector(), listOf(25f, 25f)))
    }

    @Test
    fun `천천히 비틀면 1초 안에 네 번이 안 돼서 아니다`() {
        assertEquals(0, twist(WristTwistDetector(), listOf(25f, 25f, 25f, 25f), halfMs = 400))
    }

    @Test
    fun `여러 축이 섞인 휘두름은 아니다`() {
        // 세 축이 똑같이 돌면 한 축이 70%를 못 넘는다 (넘어짐·팔 휘두르기)
        assertEquals(0, twist(WristTwistDetector(), listOf(25f, 25f, 25f, 25f), axes = floatArrayOf(1f, 1f, 1f)))
    }

    @Test
    fun `아주 빠르게 비틀어 방향이 바뀔 때 느려지는 샘플이 없어도 알아챈다`() {
        // 25rad/s 네모 물결: +, -, +, - 가 0.12초씩. 사이에 느린 샘플이 하나도 없다
        val d = WristTwistDetector()
        var hits = 0
        for (i in 0 until 24) {
            val w = if ((i / 6) % 2 == 0) 25f else -25f
            if (d.onSample(SensorSample(i * 20L, 0f, 0f, 9.81f, w, 2f, 1f))) hits++
        }
        if (d.onSample(SensorSample(480, 0f, 0f, 9.81f, 0f, 0f, 0f))) hits++
        assertEquals(1, hits)
    }

    @Test
    fun `반 바퀴마다 축과 방향과 가장 빠른 회전을 알려 준다`() {
        val turns = mutableListOf<Triple<Int, Boolean, Float>>()
        val d = WristTwistDetector(onHalfTurn = { axis, positive, m -> turns += Triple(axis, positive, m) })
        twist(d, listOf(10f, 12f))
        assertEquals(2, turns.size)
        assertEquals(Triple(1, true, turns[0].third), turns[0])
        assertEquals(false, turns[1].second)
        assertTrue(turns[0].third in 9.5f..10.01f && turns[1].third in 11.5f..12.01f)
    }

    @Test
    fun `리셋하면 세던 것을 버린다`() {
        val d = WristTwistDetector()
        assertEquals(0, twist(d, listOf(25f, 25f)))
        assertEquals(2, d.turnCount)
        d.reset()
        assertEquals(0, d.turnCount)
        assertEquals(0, twist(d, listOf(25f, 25f), startMs = 400))
        assertEquals(1, twist(d, listOf(25f, 25f, 25f, 25f), startMs = 3000))
    }
}
