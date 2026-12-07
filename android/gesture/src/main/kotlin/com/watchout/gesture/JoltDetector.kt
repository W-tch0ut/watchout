package com.watchout.gesture

/**
 * "보러 오기" 감지 — 로봇카가 강아지처럼 **무슨 일 있나 조용히 보러 오게** 하는 신호 (#45, #141).
 *
 * 낙상(묻기, [FallDetector])보다 근거가 약할 때 쓴다. 사용자에게 묻지 않고 로봇카가 와서 카메라로 보고,
 * 쓰러져 있을 때만 알린다. 시작은 [impactG]를 넘는 충격이고, 그 뒤 둘 중 하나가 맞으면 부른다.
 * - **충격 + 가만히:** 충격 [settleMs] 뒤부터 [stillMs] 동안 손목이 거의 안 돈다(자이로 크기 ≤ [stillGyroRadS]).
 *   충격 뒤 다시 충격이 오면 마지막 충격부터 다시 센다. 넘어진 뒤 그대로 누워 있는 모습이다.
 * - **충격 + 크게 내려감:** 기압계([height])로 충격 앞 [baroBeforeMs](충격 바로 앞 [baroGapMs]는 뺌) 평균 높이보다
 *   충격 뒤 [baroAfterFromMs]~[baroAfterUntilMs] 평균 높이가 [minDropM] 넘게 낮다. 같은 일의 첫 충격을 기준으로 본다.
 *
 * 왜 이렇게 바꿨나 (2026-12-04 실측, #141):
 * - 옛 규칙(1.2~4초 뒤 0.15m 내려감, 또는 4g 넘는 충격 하나)은 8분에 17번 불렀다. 타자 중에도 2.1g, 8.1g가 나왔다.
 * - 손목 기압계는 가만히 있어도 1초에 ±5cm, 타자 15분 동안 +150cm 떠돌고, 자세 변화는 5~10초 늦게 따라오며,
 *   충격 순간에는 30~40cm 튄다. 그래서 기압계는 긴 구간의 **큰 변화**에만 쓴다(사용자 결정).
 * - 충격 뒤 15초 가만히는 그날 기록에서 타자 0번, 잠 1번(전화 옴), 낙상 시험 2번 불렀다(30초와 거의 같음).
 *
 * 워치를 벗어 놓았으면([worn] = false) 부르지 않는다. 책상에 내려놓은 워치는 충격 뒤 늘 가만히 있기 때문이다.
 *
 * @param cooldownMs 한 번 부르면 이 시간 동안은 다시 부르지 않는다 (계속 따라다니지 않게)
 */
class JoltDetector(
    private val height: HeightTracker? = null,
    private val impactG: Float = 1.6f,
    private val settleMs: Long = 2_000,
    private val stillMs: Long = 15_000,
    private val stillGyroRadS: Float = 0.1f,
    private val baroGapMs: Long = 2_000,
    private val baroBeforeMs: Long = 10_000,
    private val baroAfterFromMs: Long = 5_000,
    private val baroAfterUntilMs: Long = 20_000,
    private val minDropM: Float = 0.6f,
    private val cooldownMs: Long = 300_000,
) {
    /** 왜 보러 오나 */
    enum class Reason { STILL, DROP }

    /** @property impactG 이 일에서 가장 컸던 충격(g) */
    data class Jolt(val impactG: Float, val reason: Reason)

    /** 워치를 차고 있는가. 모르면 찬 것으로 본다. false가 되면 기다리던 충격도 잊는다 */
    var worn: Boolean = true

    /** 가만히를 셀 마지막 충격 시각. 그 뒤 움직였으면 null */
    private var stillFrom: Long? = null

    /** 높이를 비교할 첫 충격 시각 (기압계가 살아 있을 때만) */
    private var dropFrom: Long? = null

    /** 지금 기다리는 일의 가장 큰 충격 */
    private var peakG = 0f
    private var lastFire: Long? = null

    /** @return 이번 샘플에서 보러 와야 하면 [Jolt], 아니면 null */
    fun onSample(s: SensorSample): Jolt? {
        if (!worn) {
            clear()
            return null
        }
        val t = s.timestampMs
        val g = s.accelG()
        if (g > impactG) {
            if (stillFrom == null && dropFrom == null) peakG = 0f
            peakG = maxOf(peakG, g)
            stillFrom = t
            if (dropFrom == null && height?.isLive(t) == true) dropFrom = t
        }
        checkStill(t, s.gyroMagnitude())?.let { return it }
        return checkDrop(t)
    }

    fun reset() {
        clear()
        lastFire = null
    }

    private fun checkStill(t: Long, gyro: Float): Jolt? {
        val from = stillFrom ?: return null
        val waited = t - from
        if (waited < settleMs) return null
        if (gyro > stillGyroRadS) {
            stillFrom = null
            return null
        }
        if (waited < settleMs + stillMs) return null
        return fire(t, Reason.STILL)
    }

    private fun checkDrop(t: Long): Jolt? {
        val at = dropFrom ?: return null
        if (t - at < baroAfterUntilMs) return null
        dropFrom = null
        val drop = height?.dropBetween(
            beforeFrom = at - baroGapMs - baroBeforeMs,
            beforeTo = at - baroGapMs,
            afterFrom = at + baroAfterFromMs,
            afterTo = at + baroAfterUntilMs,
        ) ?: return null
        if (drop < minDropM) return null
        return fire(t, Reason.DROP)
    }

    private fun fire(t: Long, reason: Reason): Jolt? {
        val g = peakG
        clear()
        if (lastFire?.let { t - it < cooldownMs } == true) return null
        lastFire = t
        return Jolt(g, reason)
    }

    private fun clear() {
        stillFrom = null
        dropFrom = null
        peakG = 0f
    }
}
