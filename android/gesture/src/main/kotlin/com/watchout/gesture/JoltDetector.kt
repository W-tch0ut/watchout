// "보러 오기"(#45, #141): 낙상보다 근거가 약할 때 묻지 않고 로봇카가 조용히 와서 카메라로 보게 하는 신호.
// 1.6g 충격 뒤 (가만히 15초) 또는 (기압계로 0.6m 넘게 내려감), 그리고 손목 방향이 25° 넘게 바뀌었을 때만 부른다.
// 기준값은 CLAUDE.md "보러 오기"와 같아야 한다. 착용 안 함·5분 쿨다운도 여기서 본다.
package com.watchout.gesture

import kotlin.math.acos
import kotlin.math.sqrt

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
 * 둘 다 **손목 방향이 [minTurnDeg] 넘게 바뀌었을 때만** 부른다. 충격 [turnBeforeFromMs]~[turnBeforeToMs] 전의 중력 방향과
 * (가만히: 가만히 있던 동안 / 내려감: 충격 [turnAfterFromMs]~[turnAfterToMs] 뒤) 중력 방향의 각도다.
 * 게임·타자 중 키를 세게 치면 1.6g가 넘고 손목은 15초 가만히 있지만, 손목 방향은 그대로다(2026-12-07 게임 중 잘못 부름).
 * 팀원 낙상 녹화(2026-12-05)에서 넘어짐은 36~106° 바뀌었다. 침대에 털썩 눕기는 119°라 걸러지지 않는다(보러 와도 괜찮은 일).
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
    private val minTurnDeg: Float = 25f,
    private val turnBeforeFromMs: Long = 1_500,
    private val turnBeforeToMs: Long = 500,
    private val turnAfterFromMs: Long = 1_000,
    private val turnAfterToMs: Long = 3_000,
) {
    /** 왜 보러 오나. [MODEL]은 학습한 낙상 모델([FallModelDetector], #163)이 부른 것 ([fromModel]) */
    enum class Reason { STILL, DROP, MODEL }

    /** @property impactG 이 일에서 가장 컸던 충격(g) */
    data class Jolt(val impactG: Float, val reason: Reason)

    // ── 상태 ──

    /** 워치를 차고 있는가. 모르면 찬 것으로 본다. false가 되면 기다리던 충격도 잊는다 */
    var worn: Boolean = true

    /** 가만히를 셀 마지막 충격 시각. 그 뒤 움직였으면 null */
    private var stillFrom: Long? = null

    /** 높이를 비교할 첫 충격 시각 (기압계가 살아 있을 때만) */
    private var dropFrom: Long? = null

    /** 지금 기다리는 일의 가장 큰 충격 */
    private var peakG = 0f
    private var lastFire: Long? = null

    /** 최근 [turnBeforeFromMs] 동안의 샘플 (충격 전 손목 방향을 재려고) */
    private val recent = ArrayDeque<SensorSample>()

    /** 이 일의 첫 충격 전 중력 방향(가속도 합). 앞 기록이 없으면 null (그때는 방향을 따지지 않는다) */
    private var beforeDir: FloatArray? = null

    /** 가만히 있던 동안 / 충격 뒤 몇 초 동안의 가속도 합 (방향 평균용) */
    private val stillSum = FloatArray(3)
    private val dropSum = FloatArray(3)

    // ── 공개 API ──

    /** @return 이번 샘플에서 보러 와야 하면 [Jolt], 아니면 null */
    fun onSample(s: SensorSample): Jolt? {
        if (!worn) {
            clear()
            return null
        }
        val t = s.timestampMs
        val g = s.accelG()
        if (g > impactG) {
            if (stillFrom == null && dropFrom == null) {
                peakG = 0f
                beforeDir = meanDir(t - turnBeforeFromMs, t - turnBeforeToMs)
            }
            peakG = maxOf(peakG, g)
            stillFrom = t
            stillSum.fill(0f)
            if (dropFrom == null && height?.isLive(t) == true) {
                dropFrom = t
                dropSum.fill(0f)
            }
        }
        dropFrom?.let { at -> if (t - at in turnAfterFromMs..turnAfterToMs) add(dropSum, s) }
        recent.addLast(s)
        while (t - recent.first().timestampMs > turnBeforeFromMs) recent.removeFirst()
        checkStill(t, s)?.let { return it }
        return checkDrop(t)
    }

    /**
     * 학습한 낙상 모델이 낙상 같다고 볼 때 (#163). 워치를 벗었거나 [cooldownMs] 안에 이미 불렀으면 null.
     * 부르면 기다리던 일(15초 가만히 등)은 잊는다. 같은 넘어짐으로 두 번 부르지 않게 쿨다운을 같이 쓴다
     */
    fun fromModel(t: Long, impactG: Float): Jolt? {
        if (!worn) return null
        peakG = impactG
        return fire(t, Reason.MODEL)
    }

    fun reset() {
        clear()
        recent.clear()
        lastFire = null
    }

    // ── 두 가지 판단 (가만히 / 크게 내려감) ──

    /** 충격 + 가만히: [settleMs] 뒤부터 [stillMs] 동안 안 돌았고 손목 방향이 바뀌었나 */
    private fun checkStill(t: Long, s: SensorSample): Jolt? {
        val from = stillFrom ?: return null
        val waited = t - from
        if (waited < settleMs) return null
        if (s.gyroMagnitude() > stillGyroRadS) {
            stillFrom = null
            return null
        }
        add(stillSum, s)
        if (waited < settleMs + stillMs) return null
        if (!turned(stillSum)) {
            stillFrom = null
            return null
        }
        return fire(t, Reason.STILL)
    }

    /** 충격 + 크게 내려감: 첫 충격 [baroAfterUntilMs] 뒤에 기압계 높이를 한 번 비교한다 */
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
        if (drop < minDropM || !turned(dropSum)) return null
        return fire(t, Reason.DROP)
    }

    /** 부르기. [cooldownMs] 안에 이미 불렀으면 null */
    private fun fire(t: Long, reason: Reason): Jolt? {
        val g = peakG
        clear()
        if (lastFire?.let { t - it < cooldownMs } == true) return null
        lastFire = t
        return Jolt(g, reason)
    }

    // ── 내부 계산 ──

    /** 기다리던 일을 잊는다 (쿨다운·최근 샘플은 남긴다) */
    private fun clear() {
        stillFrom = null
        dropFrom = null
        peakG = 0f
        beforeDir = null
    }

    private fun add(sum: FloatArray, s: SensorSample) {
        sum[0] += s.ax
        sum[1] += s.ay
        sum[2] += s.az
    }

    /** [fromMs]~[toMs] 가속도 합(방향만 쓴다). 그 구간 기록이 없으면 null */
    private fun meanDir(fromMs: Long, toMs: Long): FloatArray? {
        val sum = FloatArray(3)
        var n = 0
        for (r in recent) {
            if (r.timestampMs in fromMs..toMs) {
                add(sum, r)
                n++
            }
        }
        return if (n == 0) null else sum
    }

    /** 충격 전 방향([beforeDir])과 [after] 방향이 [minTurnDeg] 넘게 다른가. 충격 전 방향을 모르면 true */
    private fun turned(after: FloatArray): Boolean {
        val b = beforeDir ?: return true
        val nb = sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2])
        val na = sqrt(after[0] * after[0] + after[1] * after[1] + after[2] * after[2])
        if (nb == 0f || na == 0f) return true
        val cos = ((b[0] * after[0] + b[1] * after[1] + b[2] * after[2]) / (nb * na)).coerceIn(-1f, 1f)
        return Math.toDegrees(acos(cos).toDouble()) > minTurnDeg
    }
}
