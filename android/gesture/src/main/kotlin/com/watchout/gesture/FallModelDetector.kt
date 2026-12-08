// 센서 값 흐름에서 충격 후보(1.6g 넘는 1초 안 최고점)를 찾아, 2.8초 뒤 학습한 낙상 모델(FallModel)로 점수를 매긴다 (#163).
// 센서 값을 50Hz(20ms) 칸에 맞춰 옮겨 담고, 후보 고르는 규칙은 train_export.py의 candidates()와 같다.
package com.watchout.gesture

import kotlin.math.sqrt

/**
 * 학습한 낙상 모델을 센서 값 흐름에 붙인다 (#163).
 *
 * 1. 센서 값을 20ms 칸(50Hz)에 선형 보간으로 옮긴다 (워치는 대략 50Hz지만 간격이 조금씩 다르다)
 * 2. 가속도 크기가 [IMPACT_G]를 넘고 앞뒤 1초(50칸) 중 가장 큰 칸이 후보. 후보끼리는 1초 넘게 떨어져야 한다
 * 3. 후보 뒤 [FallModel.post]칸(2.8초)이 차면 앞 [FallModel.pre]칸(1.2초)과 함께 점수를 매긴다
 *
 * 입력은 착용 손 보정한 값(왼손 기준, [SensorSample.normalizedFor])이어야 한다. 학습 데이터 축이 왼손 기준이다.
 * 판단(보러 오기를 부를지)은 쓰는 쪽이 [Result.flagged]로 정한다.
 */
class FallModelDetector(private val model: FallModel = FallModel.load()) {

    /** @property impactG 후보 칸의 충격(g) @property flagged 점수가 [FallModel.cut] 이상 */
    data class Result(val impactG: Float, val score: FallModel.Score, val flagged: Boolean)

    private val size = model.pre + model.post

    // 50Hz 칸 고리 버퍼 (가속도 g, 자이로 rad/s)
    private val acc = Array(size) { DoubleArray(3) }
    private val gyr = Array(size) { DoubleArray(3) }
    private val g = DoubleArray(size)

    /** 지금까지 채운 칸 수 (다음 칸 번호) */
    private var count = 0L
    private var lastCandidate = Long.MIN_VALUE / 2
    private var prev: SensorSample? = null
    private var nextGridMs = 0L

    /** 처음부터 다시 (감지를 다시 켤 때) */
    fun reset() {
        count = 0
        lastCandidate = Long.MIN_VALUE / 2
        prev = null
    }

    /** @return 이번 샘플로 점수를 매긴 후보가 있으면 그 결과 */
    fun onSample(s: SensorSample): Result? {
        val p = prev
        prev = s
        if (p == null || s.timestampMs <= p.timestampMs || s.timestampMs - p.timestampMs > MAX_GAP_MS) {
            // 처음이거나 끊겼으면 칸을 새로 시작한다 (끊긴 사이를 메우지 않는다)
            count = 0
            lastCandidate = Long.MIN_VALUE / 2
            nextGridMs = s.timestampMs
            if (p == null || s.timestampMs > p.timestampMs) {
                push(s, s, 0.0)
                nextGridMs += GRID_MS
            }
            return null
        }
        var result: Result? = null
        while (nextGridMs <= s.timestampMs) {
            val f = (nextGridMs - p.timestampMs).toDouble() / (s.timestampMs - p.timestampMs)
            push(p, s, f)
            nextGridMs += GRID_MS
            check()?.let { result = it }
        }
        return result
    }

    /** a와 b 사이 f(0~1) 자리를 한 칸으로 넣는다 */
    private fun push(a: SensorSample, b: SensorSample, f: Double) {
        val i = (count % size).toInt()
        fun lerp(x: Float, y: Float) = x + (y - x) * f
        acc[i][0] = lerp(a.ax, b.ax) / G
        acc[i][1] = lerp(a.ay, b.ay) / G
        acc[i][2] = lerp(a.az, b.az) / G
        gyr[i][0] = lerp(a.gx, b.gx)
        gyr[i][1] = lerp(a.gy, b.gy)
        gyr[i][2] = lerp(a.gz, b.gz)
        g[i] = sqrt(acc[i][0] * acc[i][0] + acc[i][1] * acc[i][1] + acc[i][2] * acc[i][2])
        count++
    }

    /** 방금 칸으로 [FallModel.post]칸 앞 후보의 창이 찼다. 그 칸이 후보면 점수를 매긴다 */
    private fun check(): Result? {
        if (count < size) return null
        val c = count - model.post // 후보 칸 번호 (창: c - pre .. c + post - 1)
        val gc = at(g, c)
        if (gc <= IMPACT_G) return null
        // 앞 50칸 ~ 뒤 49칸 중 가장 커야 한다 (train_export.py: g[i-50:i+50].max())
        for (k in c - PEAK_HALF until c + PEAK_HALF) if (at(g, k) > gc) return null
        if (c - lastCandidate < PEAK_HALF) return null
        lastCandidate = c
        val start = c - model.pre
        val w = FallModel.Window(
            Array(size) { at(acc, start + it).copyOf() },
            Array(size) { at(gyr, start + it).copyOf() },
        )
        val score = model.score(w)
        return Result(gc.toFloat(), score, score.score >= model.cut)
    }

    private fun at(x: DoubleArray, n: Long) = x[(n % size).toInt()]
    private fun at(x: Array<DoubleArray>, n: Long) = x[(n % size).toInt()]

    companion object {
        /** 후보가 되는 충격 (g). JoltDetector·FallDetector의 충격과 같다 */
        const val IMPACT_G = 1.6

        /** 50Hz 한 칸 */
        const val GRID_MS = 20L

        /** 앞뒤 1초(50칸) 안 최고점, 후보끼리 1초 간격 */
        private const val PEAK_HALF = 50

        /** 샘플 사이가 이보다 벌어지면 끊긴 것으로 본다 */
        private const val MAX_GAP_MS = 200L

        // 학습 때 m/s² → g로 나눈 값 (Float 9.81f를 Double로 바꾸면 조금 달라서 따로 둔다)
        private const val G = 9.81
    }
}
