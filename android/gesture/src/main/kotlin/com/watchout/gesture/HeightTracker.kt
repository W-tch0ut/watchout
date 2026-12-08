// 워치 기압계로 손목 높이가 얼마나 내려갔는지 본다 (#45, #141).
// dropSince: 충격 전후 높이(FallDetector 높이 경로, 워치 앱은 지금 안 씀), dropBetween: 긴 구간 큰 변화(JoltDetector 보러 오기).
// 기압 원본은 메모리에 40초만 두고 저장하거나 보내지 않는다.
package com.watchout.gesture

/**
 * 워치 기압계로 **손목 높이가 얼마나 내려갔는지** 본다 (#45).
 *
 * 공기에도 무게가 있어서 낮은 곳일수록 기압이 높다. 땅 가까이에서는 1m 내려가면 약 12Pa(0.12hPa) 오른다.
 * 워치의 기압계(LPS28DFW)는 몇 Pa까지 구분하므로 수십 cm 차이를 알 수 있다.
 *
 * 넘어지면 손목이 서 있을 때(약 0.8m)보다 바닥 근처(0.1~0.2m)로 내려가 그대로 있다.
 * 손짓은 아무리 세게 해도 끝나면 손이 원래 높이 근처로 돌아온다. 그래서 충격 뒤 높이를 보면 둘을 가를 수 있다.
 *
 * 충격 **전** 높이는 [BEFORE_MS] 동안을 0.5초씩 나눠 평균낸 것 중 **가장 낮은 높이**로 잡는다.
 * 손을 들고 손짓한 뒤 내리는 경우(들었던 높이 → 원래 높이)를 "내려갔다"로 착각하지 않기 위해서다.
 * 충격 **후** 높이는 마지막 [AFTER_MS] 평균이다. 기압계 값이 조금씩 떨려서 평균을 낸다.
 *
 * 문을 세게 닫거나 에어컨 바람에도 기압이 조금 흔들리므로, 충격·정지와 **함께** 써야 한다.
 * 데이터는 [KEEP_MS]만 기억하고 버린다 (원본 기압 값은 저장하거나 보내지 않는다).
 */
class HeightTracker {
    // ── 상태 (최근 [KEEP_MS] 동안의 기압 값) ──

    private val times = ArrayDeque<Long>()
    private val pressures = ArrayDeque<Float>()

    /** 마지막 기압 값의 시각 (없으면 null) */
    val lastMs: Long? get() = times.lastOrNull()

    // ── 공개 API ──

    /** @param hPa 기압 (Android pressure 센서 단위 hPa) */
    fun onPressure(tMs: Long, hPa: Float) {
        times.addLast(tMs)
        pressures.addLast(hPa)
        while (times.isNotEmpty() && tMs - times.first() > KEEP_MS) {
            times.removeFirst()
            pressures.removeFirst()
        }
    }

    /** 기압 값이 최근까지 들어오고 있는지 (기압계가 없거나 멈췄으면 false) */
    fun isLive(nowMs: Long): Boolean = lastMs?.let { nowMs - it <= LIVE_MS } == true

    /**
     * 충격([impactMs]) 전보다 지금([nowMs]) 손목이 얼마나 내려갔는지(m). 올라갔으면 음수.
     * 충격 전이나 지금의 기압 값이 없으면 null.
     */
    fun dropSince(impactMs: Long, nowMs: Long): Float? {
        val after = mean(nowMs - AFTER_MS, nowMs) ?: return null
        var lowest: Float? = null // 충격 전 가장 낮았던 높이 = 가장 높았던 기압
        var from = impactMs - BEFORE_MS
        while (from < impactMs - GAP_MS) {
            val to = minOf(from + BUCKET_MS, impactMs - GAP_MS)
            mean(from, to)?.let { p -> lowest = lowest?.let { maxOf(it, p) } ?: p }
            from = to
        }
        val before = lowest ?: return null
        return (after - before) * PA_PER_HPA / PA_PER_M
    }

    /**
     * [beforeFrom]~[beforeTo] 평균 높이보다 [afterFrom]~[afterTo] 평균 높이가 얼마나 낮은지(m). 올라갔으면 음수.
     * 어느 한쪽에 기압 값이 없으면 null.
     *
     * "보러 오기"의 **큰 변화** 확인용이다 ([JoltDetector]). 손목 기압계는 1초에 ±5cm 떨리고 수십 초에 수십 cm씩 떠돌며,
     * 충격 순간에는 30~40cm 튀고, 자세가 바뀌어도 5~10초 늦게 따라온다 (2026-12-04 실측). 그래서 짧은 구간을 보지 않고
     * 충격 앞뒤를 비우고 긴 구간끼리 평균을 비교한다.
     */
    fun dropBetween(beforeFrom: Long, beforeTo: Long, afterFrom: Long, afterTo: Long): Float? {
        val before = mean(beforeFrom, beforeTo) ?: return null
        val after = mean(afterFrom, afterTo) ?: return null
        return (after - before) * PA_PER_HPA / PA_PER_M
    }

    fun reset() {
        times.clear()
        pressures.clear()
    }

    // ── 내부 계산 ──

    /** [fromMs]~[toMs] 기압 평균 (hPa). 그 구간에 값이 없으면 null */
    private fun mean(fromMs: Long, toMs: Long): Float? {
        var sum = 0.0
        var n = 0
        for (i in times.indices) {
            if (times[i] in fromMs..toMs) {
                sum += pressures[i]
                n++
            }
        }
        return if (n == 0) null else (sum / n).toFloat()
    }

    companion object {
        /** 땅 가까이에서 1m 내려갈 때 오르는 기압 (Pa) */
        const val PA_PER_M = 12f
        private const val PA_PER_HPA = 100f
        /** 보러 오기가 충격 12초 전 ~ 20초 뒤를 보므로 그보다 넉넉히 기억한다 */
        const val KEEP_MS = 40_000L
        /** [dropSince]: 충격 전 높이를 찾는 구간과 충격 후 평균 구간 */
        const val BEFORE_MS = 4_000L
        const val AFTER_MS = 700L

        /** [dropSince]: 충격 전 구간을 이만큼씩 나눠 평균 낸다 */
        private const val BUCKET_MS = 500L
        /** 충격 바로 앞(넘어지는 중)은 "전 높이"에 넣지 않는다 */
        private const val GAP_MS = 300L
        /** 마지막 기압 값이 이보다 오래됐으면 기압계가 멈춘 것으로 본다 */
        private const val LIVE_MS = 2_000L
    }
}
