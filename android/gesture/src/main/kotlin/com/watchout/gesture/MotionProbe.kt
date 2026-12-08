// 개발자 모드 측정 도구 (#141): 1초마다 움직임(가속도 흔들림, 자이로, 기압 높이 변화)을 숫자 몇 개로 요약한다.
// 누워 있기·걷기 등을 기록해 "가만히"·"큰 움직임" 기준을 고르는 데 쓴다. 원본 값은 내보내지 않는다.
package com.watchout.gesture

import java.util.Locale
import kotlin.math.abs
import kotlin.math.sqrt

/**
 * "가만히 있음"과 "큰 움직임" 기준을 실제 생활에 맞추기 위한 측정 도구 (#141, 개발자 모드에서만 쓴다).
 *
 * [windowMs]마다 그동안의 움직임을 숫자 몇 개로 요약한다. 누워 있기·TV 보기·걷기·손 흔들기를 1분씩 기록해서
 * 요약 값을 비교하면, 30초 지켜보기에 쓸 "가만히"·"큰 움직임" 기준을 고를 수 있다.
 * 원본 센서 값은 내보내지 않고 요약 숫자만 돌려준다 (CLAUDE.md: 센서 원본을 로그로 보내지 않는다).
 */
class MotionProbe(private val windowMs: Long = 1000) {

    /** 한 구간([windowMs])의 요약 */
    data class Summary(
        /** 구간 시작 시각 (센서 시각, ms) */
        val startMs: Long,
        val samples: Int,
        /** 가속도 크기(g)의 표준편차. 가만히 있으면 0에 가깝다 */
        val accStdG: Float,
        /** |g − 1| 의 가장 큰 값. 지금 낙상 "정지" 기준은 0.3 이하 */
        val accMaxDevG: Float,
        /** 자이로 크기 평균 (rad/s) */
        val gyroMean: Float,
        /** 자이로 크기 최대 (rad/s). 지금 낙상 "정지" 기준은 0.8 이하 */
        val gyroMax: Float,
        /**
         * 기압계로 본 높이: 측정을 시작한 때보다 이 구간 평균이 몇 cm 높은지 (#141, 기압계 잡음 확인용).
         * 절대 높이가 아니라 상대 변화다. 이 구간에 기압 값이 없으면 null
         */
        val heightCm: Float? = null,
    ) {
        /** 지금 낙상 감지의 "정지" 기준([FallDetector])을 이 구간 내내 지켰나. 비교용 */
        val stillByFallRule: Boolean get() = gyroMax <= FALL_STILL_GYRO && accMaxDevG <= FALL_STILL_ACC_DEV

        override fun toString(): String =
            "n=%d accStd=%.3fg accDev=%.2fg gyroMean=%.2f gyroMax=%.2f fallStill=%s h=%s"
                .format(
                    Locale.ROOT, samples, accStdG, accMaxDevG, gyroMean, gyroMax,
                    if (stillByFallRule) "Y" else "N",
                    heightCm?.let { "%+.0fcm".format(Locale.ROOT, it) } ?: "?",
                )
    }

    // ── 상태 (지금 구간의 합계) ──

    /** 높이의 기준 기압 (측정 시작 뒤 첫 값, hPa). 절대 기압은 밖으로 내보내지 않는다 */
    private var basePressure: Float? = null
    private var pressureSum = 0.0
    private var pressureN = 0

    private var start: Long? = null
    private var n = 0
    private var sumG = 0.0
    private var sumG2 = 0.0
    private var maxDev = 0f
    private var sumGyro = 0.0
    private var maxGyro = 0f

    // ── 공개 API ──

    /** 기압 값을 넣는다 (hPa). 센서 스레드에서 [onSample]과 같은 스레드로 부른다 */
    fun onPressure(hPa: Float) {
        if (basePressure == null) basePressure = hPa
        pressureSum += hPa
        pressureN++
    }

    /** 샘플을 넣는다. 구간이 끝났으면 끝난 구간의 요약을 돌려준다 (이 샘플은 다음 구간의 첫 샘플). */
    fun onSample(s: SensorSample): Summary? {
        val t = s.timestampMs
        val begun = start
        val done = if (begun != null && t - begun >= windowMs) summary(begun).also { resetWindow() } else null
        if (start == null) start = t
        val g = s.accelG()
        val gyro = s.gyroMagnitude()
        n++
        sumG += g
        sumG2 += g.toDouble() * g
        maxDev = maxOf(maxDev, abs(g - 1f))
        sumGyro += gyro
        maxGyro = maxOf(maxGyro, gyro)
        return done
    }

    /** 처음부터 다시 (감지를 다시 켤 때). 높이 기준도 새로 잡는다 */
    fun reset() {
        resetWindow()
        basePressure = null
    }

    // ── 내부 계산 ──

    private fun resetWindow() {
        pressureSum = 0.0
        pressureN = 0
        start = null
        n = 0
        sumG = 0.0
        sumG2 = 0.0
        maxDev = 0f
        sumGyro = 0.0
        maxGyro = 0f
    }

    private fun summary(begun: Long): Summary {
        val mean = sumG / n
        val variance = (sumG2 / n - mean * mean).coerceAtLeast(0.0)
        return Summary(
            startMs = begun,
            samples = n,
            accStdG = sqrt(variance).toFloat(),
            accMaxDevG = maxDev,
            gyroMean = (sumGyro / n).toFloat(),
            gyroMax = maxGyro,
            heightCm = basePressure?.takeIf { pressureN > 0 }?.let { base ->
                // 낮을수록 기압이 높다: 기압이 오르면 내려간 것 (1m에 약 12Pa, [HeightTracker.PA_PER_M])
                ((base - pressureSum / pressureN) * 100.0 / HeightTracker.PA_PER_M * 100.0).toFloat()
            },
        )
    }

    companion object {
        /** [FallDetector]의 정지 기준과 같은 값 (CLAUDE.md "충격(낙상 의심) 감지") */
        const val FALL_STILL_GYRO = 0.8f
        const val FALL_STILL_ACC_DEV = 0.3f
    }
}
