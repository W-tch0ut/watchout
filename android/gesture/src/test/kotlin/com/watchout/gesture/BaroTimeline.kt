// 테스트 도우미: 가속도 크기와 손목 높이(→ 기압)를 정하는 가짜 시간 흐름 (20ms 간격).
// HeightTracker·FallDetector·JoltDetector 테스트가 원본 센서 데이터 대신 쓴다.
package com.watchout.gesture

/**
 * 가속도 크기 + 손목 높이를 정하는 가짜 시간 흐름 (20ms 간격). 원본 센서 데이터 대신 테스트에서 만들어 쓴다.
 * 높이(m)는 기압(hPa)으로 바꿔 [HeightTracker]에 넣는다 (1m 내려가면 0.12hPa 오른다).
 */
class BaroTimeline(startHeightM: Float = 0.8f) {
    data class Step(val sample: SensorSample, val hPa: Float)

    var t = 0L
    var heightM = startHeightM
    val steps = mutableListOf<Step>()

    /**
     * [ms] 동안 가속도 [accelG], 높이는 [toHeightM]까지 고르게 바뀐다 (null이면 그대로)
     * @param tilted true면 손목이 90° 돌아간 자세 (중력이 X축으로). 넘어진 뒤 손목 방향이 바뀐 것을 흉내 낸다
     */
    fun hold(ms: Long, accelG: Float, toHeightM: Float? = null, gyro: Float = 0f, tilted: Boolean = false) {
        val from = heightM
        val to = toHeightM ?: heightM
        val start = t
        val end = t + ms
        while (t < end) {
            val h = from + (to - from) * (t - start) / ms
            val a = accelG * 9.81f
            val sample = if (tilted) SensorSample(t, a, 0f, 0f, gyro, 0f, 0f) else SensorSample(t, 0f, 0f, a, gyro, 0f, 0f)
            steps += Step(sample, toHPa(h))
            t += 20
        }
        heightM = to
    }

    /** 높이를 먼저 넣고 샘플을 넘겨, 결과가 나온 것만 모은다 */
    fun <T : Any> run(height: HeightTracker, onSample: (SensorSample) -> T?): List<T> = steps.mapNotNull {
        height.onPressure(it.sample.timestampMs, it.hPa)
        onSample(it.sample)
    }

    companion object {
        fun toHPa(heightM: Float) = 1013.25f - heightM * HeightTracker.PA_PER_M / 100f
    }
}
