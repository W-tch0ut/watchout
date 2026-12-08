// GestureGate·GestureGateFeatures·GradientTrees·GateDataDump 테스트 (#44). 손으로 만든 작은 모델과 가짜 녹화만 쓴다.
package com.watchout.gesture

import com.watchout.gesture.tools.GateDataDump
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import java.util.Locale
import kotlin.math.PI
import kotlin.math.sin

class GestureGateTest {

    /** 마지막 특징(자이로 크기 뒤 1/3 평균)이 1 넘으면 제스처로 보는 트리 하나짜리 모델 */
    private val tinyModel = """
        # 테스트용
        gesturegate 1 cut 0.5 keep 0.95
        model gate ${GestureGateFeatures.COUNT} 0.0 1
        tree 3
        0 ${GestureGateFeatures.COUNT - 1} 1.0 1 1 2 0
        1 0 0 0 0 0 -2
        1 0 0 0 0 0 2
        ref gate 3 0.1 0.5 0.9
    """.trimIndent()

    private fun frames(n: Int, gyro: (Int) -> Float) =
        List(n) { MotionFrame(it * 20L, 0.1f * it, 0f, -0.2f, 0f, gyro(it), 0f) }

    @Test
    fun `특징 수와 이름 수가 같다`() {
        assertEquals(GestureGateFeatures.COUNT, GestureGateFeatures.names.size)
        assertEquals(GestureGateFeatures.COUNT, GestureGateFeatures.of(frames(30) { 1f }).size)
    }

    @Test
    fun `특징 몇 개를 손으로 확인한다`() {
        val f = GestureGateFeatures.of(frames(31) { it.toFloat() })
        val n = GestureGateFeatures.names
        assertEquals(15.0, f[n.indexOf("gy_mean")], 1e-9)
        assertEquals(30.0, f[n.indexOf("gy_max")], 1e-9)
        assertEquals(1.0, f[n.indexOf("gy_argmax")], 1e-9) // 끝에서 가장 크다
        assertEquals(1.0, f[n.indexOf("gy_dmax")], 1e-9)
        assertEquals(0.6, f[n.indexOf("dur_s")], 1e-9)
        assertEquals(0.2, f[n.indexOf("lz_mean")].let { -it }, 1e-6)
    }

    @Test
    fun `손으로 만든 모델로 통과와 막기를 가른다`() {
        val gate = GestureGate.parse(tinyModel.byteInputStream())
        assertEquals(0.5, gate.cut)
        val strong = gate.check(frames(30) { 3f })
        val weak = gate.check(frames(30) { 0.2f })
        assertTrue(strong.pass)
        assertFalse(weak.pass)
        // 잎 값 +2 → 확률 sigmoid(2), 순위는 0.5~0.9 사이를 이어서
        assertEquals(1 / (1 + Math.exp(-2.0)), strong.proba, 1e-12)
        assertEquals(0.5 + 0.5 * (strong.proba - 0.5) / 0.4, strong.score, 1e-12)
    }

    @Test
    fun `특징 수가 다른 모델은 읽지 않는다`() {
        val bad = tinyModel.replace("model gate ${GestureGateFeatures.COUNT}", "model gate 5")
        assertThrows<IllegalArgumentException> { GestureGate.parse(bad.byteInputStream()) }
    }

    @Test
    fun `아직 학습한 문지기 파일이 없으면 null`() {
        // 우리 워치 녹화가 모이면 resources/gesture_gate.txt가 생기고 이 테스트를 바꾼다
        assertNull(GestureGate.load())
    }

    // ── 학습 표 만들기 (PC 도구) ──

    /** 50Hz 2.5초 녹화. 1초쯤 y축으로 0.4초 동안 6rad/s까지 돌린다 */
    private fun recordingCsv(label: String): String = buildString {
        append("# label=$label,hand=LEFT,rate_hz=50,started_at=2026-12-07T10:00:00+09:00\n")
        append(GestureRecording.HEADER).append('\n')
        for (k in 0 until 125) {
            val t = k * 20
            val w = if (t in 1000..1400) 6f * sin(PI * (t - 1000) / 400).toFloat() else 0f
            append(String.format(Locale.ROOT, "%d,0,0,9.81,0,%.4f,0\n", t, w))
        }
    }

    @Test
    fun `제스처 녹화는 제스처(1), 일상 동작 녹화는 평소 움직임(0)으로 한 줄`() {
        val push = GateDataDump.fromRecording("push__20261207-100000-000.csv", recordingCsv("push"))
        assertNotNull(push)
        assertEquals(1, push!!.label)
        assertEquals("push@20261207", push.group)
        assertEquals(GestureGateFeatures.COUNT, push.features.size)
        assertEquals(0, GateDataDump.fromRecording("idle__20261207-100000-000.csv", recordingCsv("idle"))!!.label)
    }

    @Test
    fun `연속 기록은 가속도마다 최근 자이로를 붙이고 18ms보다 가까운 값은 버린다`() {
        val text = """
            # watchout session v1,hand=RIGHT,imu_period_us=5000
            epoch_ms,sensor,values...
            1000,acc,0,0,9.81
            1001,gyr,0.1,0.2,0.3
            1005,acc,0,0,9.81
            1015,acc,0,0,9.81
            1025,acc,1,2,3
            1026,ppg,123
            1045,acc,4,5,6
        """.trimIndent()
        val (samples, hand) = GateDataDump.sessionSamples(text)
        assertEquals(WearingHand.RIGHT, hand)
        // 1000은 자이로 전이라 버림, 1015는 1005와 10ms라 버림
        assertEquals(listOf(1005L, 1025L, 1045L), samples.map { it.timestampMs })
        assertEquals(0.2f, samples[1].gy)
        assertEquals(4f, samples[2].ax)
    }

    @Test
    fun `연속 기록 속 움직임은 모두 평소 움직임(0)이고 기록 시간을 센다`() {
        val text = buildString {
            append("# watchout session v1,hand=LEFT\n").append(SessionCsv.HEADER).append('\n')
            // 100Hz 10초. 3초·6초쯤 0.4초씩 돌린다
            for (k in 0 until 1000) {
                val t = 1_000_000L + k * 10
                val r = k * 10 % 3000
                val w = if (k >= 250 && r in 0..400) 6f * sin(PI * r / 400).toFloat() else 0f
                append("$t,gyr,0,${String.format(Locale.ROOT, "%.4f", w)},0\n")
                append("$t,acc,0,0,9.81\n")
            }
        }
        val (rows, ms) = GateDataDump.fromSession("session__x.csv", text)
        assertTrue(rows.isNotEmpty())
        assertTrue(rows.all { it.label == 0 && it.group == "session__x.csv" })
        assertEquals(9980L, ms) // 100Hz를 20ms로 솎으면 마지막으로 남는 값은 9980ms
        val table = GateDataDump.table(rows, ms)
        assertTrue(table.startsWith("label,group,file,start_ms,lx_mean,"))
        assertTrue(table.trimEnd().endsWith("# hours 0.0028"))
    }
}
