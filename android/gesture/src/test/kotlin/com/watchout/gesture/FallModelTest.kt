// FallModel·FallModelDetector 테스트 (#163). 실제 센서 녹화는 쓰지 않는다:
// fall_model_vectors.txt는 train_export.py가 만든 가짜 창 4개와 Python(sklearn)이 낸 점수다. Kotlin이 같은 점수를 내는지 본다.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import kotlin.math.abs

class FallModelTest {
    private val model = FallModel.load()

    /** fall_model_vectors.txt: "window" 다음 200줄(ax ay az gx gy gz), 그다음 "expect p1 p2 score" */
    private fun vectors(): List<Pair<FallModel.Window, DoubleArray>> {
        val lines = javaClass.getResourceAsStream("/fall_model_vectors.txt")!!.bufferedReader().readLines()
            .filter { it.isNotBlank() && !it.startsWith("#") }
        val out = mutableListOf<Pair<FallModel.Window, DoubleArray>>()
        var i = 0
        while (i < lines.size) {
            check(lines[i] == "window")
            val rows = (1..200).map { k -> lines[i + k].split(" ").map(String::toDouble) }
            val expect = lines[i + 201].split(" ").drop(1).map(String::toDouble).toDoubleArray()
            out += FallModel.Window(
                rows.map { doubleArrayOf(it[0], it[1], it[2]) }.toTypedArray(),
                rows.map { doubleArrayOf(it[3], it[4], it[5]) }.toTypedArray(),
            ) to expect
            i += 202
        }
        return out
    }

    @Test
    fun `모델 파일을 읽는다`() {
        assertEquals(60, model.pre)
        assertEquals(140, model.post)
        assertEquals(0.97, model.cut)
    }

    @Test
    fun `Python과 같은 확률과 점수를 낸다`() {
        val v = vectors()
        assertEquals(4, v.size)
        for ((w, e) in v) {
            val s = model.score(w)
            assertEquals(e[0], s.p1, 1e-6)
            assertEquals(e[1], s.p2, 1e-6)
            assertEquals(e[2], s.score, 1e-6)
        }
    }

    // ── 흐름에 붙이기 ──

    /** 50Hz(20ms)로 [n]개. [f]는 칸 번호 → (가속도 m/s², 자이로) */
    private fun feed(d: FallModelDetector, from: Int, n: Int, f: (Int) -> FloatArray): List<Pair<Int, FallModelDetector.Result>> {
        val out = mutableListOf<Pair<Int, FallModelDetector.Result>>()
        for (k in from until from + n) {
            val v = f(k)
            d.onSample(SensorSample(k * 20L, v[0], v[1], v[2], v[3], v[4], v[5]))?.let { out += k to it }
        }
        return out
    }

    private val still = floatArrayOf(0f, 0f, 9.81f, 0f, 0f, 0f)

    @Test
    fun `충격 하나는 2_8초 뒤에 한 번 점수를 매긴다`() {
        val d = FallModelDetector(model)
        val hits = feed(d, 0, 600) { k ->
            when (k) {
                300 -> floatArrayOf(0f, 0f, 40f, 0f, 0f, 0f) // 약 4g
                301 -> floatArrayOf(0f, 0f, 25f, 0f, 0f, 0f) // 같은 충격의 뒤 칸 (최고점이 아님)
                else -> still
            }
        }
        assertEquals(1, hits.size)
        val (at, r) = hits[0]
        assertEquals(300 + 139, at) // 후보 뒤 139칸이 들어온 순간
        assertEquals(40f / 9.81f, r.impactG, 1e-3f)
        assertEquals(r.score.score >= model.cut, r.flagged)
    }

    @Test
    fun `1초 안의 두 충격은 큰 쪽 하나만 본다`() {
        val d = FallModelDetector(model)
        val hits = feed(d, 0, 700) { k ->
            when (k) {
                300 -> floatArrayOf(0f, 0f, 30f, 0f, 0f, 0f)
                330 -> floatArrayOf(0f, 0f, 45f, 0f, 0f, 0f)
                else -> still
            }
        }
        assertEquals(listOf(330 + 139), hits.map { it.first })
    }

    @Test
    fun `1_6g 아래는 후보가 아니다`() {
        val d = FallModelDetector(model)
        assertTrue(feed(d, 0, 600) { if (it == 300) floatArrayOf(0f, 0f, 15f, 0f, 0f, 0f) else still }.isEmpty())
    }

    @Test
    fun `창이 덜 찼을 때 끊기면 점수를 매기지 않고 새로 센다`() {
        val d = FallModelDetector(model)
        assertTrue(feed(d, 0, 150) { if (it == 100) floatArrayOf(0f, 0f, 40f, 0f, 0f, 0f) else still }.isEmpty())
        // 1초 끊긴 뒤 다시: 끊기기 전 충격은 버리고, 새 충격은 본다
        val hits = feed(d, 200, 400) { if (it == 400) floatArrayOf(0f, 0f, 40f, 0f, 0f, 0f) else still }
        assertEquals(1, hits.size)
    }

    @Test
    fun `간격이 고르지 않아도 50Hz 칸에 맞춰 같은 창을 만든다`() {
        // 10ms·30ms가 번갈아 와도(평균 20ms) 칸 수는 그대로다
        val d = FallModelDetector(model)
        var t = 0L
        var hit: FallModelDetector.Result? = null
        var hitAt = 0L
        for (k in 0 until 600) {
            val a = if (t == 6000L) 40f else 9.81f
            d.onSample(SensorSample(t, 0f, 0f, a, 0f, 0f, 0f))?.let { hit = it; hitAt = t }
            t += if (k % 2 == 0) 10 else 30
        }
        assertNotNull(hit)
        assertTrue(abs(hitAt - (6000 + 139 * 20)) <= 30)
    }
}
