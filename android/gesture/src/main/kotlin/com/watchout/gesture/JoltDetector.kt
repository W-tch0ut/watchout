package com.watchout.gesture

import kotlin.math.sqrt

/**
 * "쿵!" 감지 — 로봇카가 강아지처럼 **무슨 일 있나 보러 오게** 하는 신호 (#45).
 *
 * 진짜 강아지가 주인이 쿵 하고 넘어지거나 주저앉으면 쳐다보고 다가오듯, 낙상까지는 아니어도 몸이 털썩 내려가면
 * 로봇카를 부른다. 로봇카가 와서 카메라로 보고, 쓰러져 있을 때만 알린다. 그래서 [FallDetector]보다 **느슨하게** 잡는다
 * (괜히 와 보는 일이 조금 있어도 괜찮다. 팀 결정).
 *
 * 시작은 셋 중 하나다.
 * - **충격 + 높이:** [impactG]를 넘는 충격 뒤 [checkFromMs]~[checkUntilMs] 사이에 손목이 [minDropM] 넘게 내려가 있음
 *   (기압계 [height]가 있을 때). 손짓은 세게 해도 끝나면 손이 원래 높이로 돌아오므로 걸러진다.
 * - **자유낙하 + 충격:** [freeFallMinMs] 넘게 가벼웠다가 [impactWindowMs] 안에 충격 (기압계 없이도 된다).
 * - **센 충격:** [impactOnlyG]를 넘으면 높이와 상관없이 (손짓은 실측 1.9~3.4g. 아주 세게 하면 가끔 와도 괜찮다).
 *
 * 실제 워치 측정 (2026-11-30, ImpactProbe): 실제로 넘어져도 손목에는 자유낙하가 거의 없었다(0~60ms).
 * 충격은 1.8~3.4g, 손짓도 1.9~3.3g라 충격만으로는 가를 수 없어 높이를 함께 본다.
 *
 * @param cooldownMs 한 번 부르면 이 시간 동안은 다시 부르지 않는다 (계속 따라다니지 않게)
 */
class JoltDetector(
    private val height: HeightTracker? = null,
    private val freeFallG: Float = 0.5f,
    private val freeFallMinMs: Long = 150,
    private val impactG: Float = 1.6f,
    private val impactWindowMs: Long = 800,
    // 2026-12-01 팀 결정: "그냥이라도 보러 오는 횟수가 많아지게" → 높이 0.3→0.15m, 센 충격 6→4g, 대기 30→20초
    private val minDropM: Float = 0.15f,
    private val impactOnlyG: Float = 4f,
    private val checkFromMs: Long = 1_200,
    private val checkUntilMs: Long = 4_000,
    private val cooldownMs: Long = 20_000,
) {
    private var freeFallStart: Long? = null
    private var freeFallEnd: Long? = null
    private var lastJolt: Long? = null

    /** 높이를 확인할 충격 (시각, 크기). 없으면 null */
    private var pendingAt: Long? = null
    private var pendingG = 0f

    /** @return 이번 샘플에서 "쿵!"이 감지되면 충격 크기(g), 아니면 null */
    fun onSample(s: SensorSample): Float? {
        val g = sqrt(s.ax * s.ax + s.ay * s.ay + s.az * s.az) / MotionSegmenter.GRAVITY
        val t = s.timestampMs

        if (g > impactG && height?.isLive(t) == true) {
            // 더 늦은 충격을 기준으로 다시 본다 (충격 전 높이는 4초를 거슬러 보므로 넘어지기 전 높이가 남는다)
            pendingG = if (pendingAt != null) maxOf(pendingG, g) else g
            pendingAt = t
        }
        if (g > impactOnlyG) fire(t, g)?.let { return it }
        checkHeight(t)?.let { return fire(t, it) }
        return checkFreeFall(t, g)?.let { fire(t, it) }
    }

    private fun checkHeight(t: Long): Float? {
        val at = pendingAt ?: return null
        val waited = t - at
        if (waited > checkUntilMs) {
            pendingAt = null
            return null
        }
        if (waited < checkFromMs) return null
        val drop = height?.dropSince(at, t) ?: return null
        if (drop < minDropM) return null
        pendingAt = null
        return pendingG
    }

    private fun checkFreeFall(t: Long, g: Float): Float? {
        if (g < freeFallG) {
            if (freeFallStart == null) freeFallStart = t
            freeFallEnd = null
            return null
        }
        // 자유낙하가 막 끝났다: 충분히 길었으면 충격을 기다린다
        freeFallStart?.let { start ->
            freeFallEnd = if (t - start >= freeFallMinMs) t else null
            freeFallStart = null
        }
        val end = freeFallEnd ?: return null
        if (t - end > impactWindowMs) {
            freeFallEnd = null
            return null
        }
        if (g <= impactG) return null
        freeFallEnd = null
        return g
    }

    private fun fire(t: Long, g: Float): Float? {
        if (lastJolt?.let { t - it < cooldownMs } == true) return null
        lastJolt = t
        pendingAt = null
        return g
    }
}
