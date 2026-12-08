// 개발자 모드 측정 도구 (#45): 큰 충격마다 직전 1.2초 동안 손목이 얼마나 가벼워졌는지 요약한다.
// 낙상 기준값(자유낙하 길이 등)을 실제 움직임에 맞추는 데 썼다. 원본 값은 내보내지 않고 요약 숫자만 준다.
package com.watchout.gesture

import java.util.Locale

/**
 * 낙상·"쿵!" 기준값을 실제 움직임에 맞추기 위한 측정 도구 (#45, 개발자 모드에서만 쓴다).
 *
 * 큰 충격([triggerG] 이상)이 올 때마다 **충격 직전 [lookbackMs] 동안** 손목이 얼마나 가벼워졌는지 요약한다.
 * 원본 센서 값은 내보내지 않고 요약 숫자만 돌려준다 (CLAUDE.md: 센서 원본을 로그로 보내지 않는다).
 */
class ImpactProbe(
    private val triggerG: Float = 1.8f,
    private val lookbackMs: Long = 1200,
    private val refractoryMs: Long = 1500,
) {
    /** 충격 하나의 요약 */
    data class Summary(
        val peakG: Float,
        /** 충격 전 가장 가벼웠던 값 */
        val minG: Float,
        /** 충격 전 0.5g / 0.6g / 0.8g 아래로 **이어진** 가장 긴 시간 (ms) */
        val below05Ms: Long,
        val below06Ms: Long,
        val below08Ms: Long,
    ) {
        override fun toString(): String =
            "peak=%.2fg min=%.2fg run<0.5g=%dms run<0.6g=%dms run<0.8g=%dms"
                .format(Locale.ROOT, peakG, minG, below05Ms, below06Ms, below08Ms)
    }

    // ── 상태 (최근 [lookbackMs] 동안의 g 값) ──

    private val times = ArrayDeque<Long>()
    private val values = ArrayDeque<Float>()
    private var lastTrigger: Long? = null

    // ── 공개 API ──

    /** 샘플을 넣는다. 큰 충격이면 그 직전 요약을 돌려준다 ([refractoryMs] 안의 다음 충격은 무시) */
    fun onSample(s: SensorSample): Summary? {
        val g = s.accelG()
        val t = s.timestampMs
        while (times.isNotEmpty() && t - times.first() > lookbackMs) {
            times.removeFirst()
            values.removeFirst()
        }
        val summary = if (g >= triggerG && lastTrigger?.let { t - it < refractoryMs } != true && times.isNotEmpty()) {
            lastTrigger = t
            Summary(
                peakG = g,
                minG = values.min(),
                below05Ms = longestRun(0.5f),
                below06Ms = longestRun(0.6f),
                below08Ms = longestRun(0.8f),
            )
        } else {
            null
        }
        times.addLast(t)
        values.addLast(g)
        return summary
    }

    // ── 내부 계산 ──

    /** [limit]보다 가벼운 값이 이어진 가장 긴 시간 (ms) */
    private fun longestRun(limit: Float): Long {
        var best = 0L
        var start: Long? = null
        for (i in values.indices) {
            if (values[i] < limit) {
                if (start == null) start = times[i]
                best = maxOf(best, times[i] - start)
            } else {
                start = null
            }
        }
        return best
    }
}
