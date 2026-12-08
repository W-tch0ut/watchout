// 손목 빠르게 두 번 돌리기 → 낙상 확인 "괜찮으세요?"를 화면 누르지 않고 끄기 (#141).
// 한 축 70% 이상인 반 바퀴 4개가 같은 축에서 번갈아 1초 안, 하나하나 ≥ 7rad/s, 평균 ≥ 15rad/s.
// 기준값은 CLAUDE.md "충격(낙상 의심) 감지"의 취소 규칙과 같아야 한다.
package com.watchout.gesture

import kotlin.math.abs
import kotlin.math.max

/**
 * 손목을 **빠르게 두 번 돌리기**(바깥 → 안 → 바깥 → 안)를 알아챈다 (#141).
 * 낙상 확인 "괜찮으세요?"를 화면을 누르지 않고 끄는 데 쓴다. 갤럭시 워치의 "손목을 두 번 돌려 전화 거절"과 비슷하다.
 *
 * 쓰러진 사람의 버둥거림(발작 포함)이 우연히 "괜찮아요"로 잡히면 위험하다. 그래서 일부러 빠르고 세게 해야만 되게 잡는다.
 * - 회전이 [minRadS]보다 빠르고 한 축이 회전의 [dominance] 이상이면 "반 바퀴"(한 방향 돌림)로 본다
 *   (손목 비틀기는 팔뚝 축 하나로 돈다. 팔을 휘두르거나 넘어지면 여러 축이 섞인다)
 * - 같은 축에서 방향이 번갈아 바뀌는 반 바퀴 [requiredTurns]개가 [windowMs] 안에 있고,
 *   하나하나가 [turnRadS]보다 빠르고, 넷의 최고 회전 평균이 [meanRadS]보다 빨라야 한다.
 *   약한 반 바퀴가 끼면 처음부터 다시 센다. 다만 **다른 축**의 반 바퀴가 [meanRadS]보다 약하면 비트는 사이의
 *   잠깐 흔들림으로 보고 건너뛴다(세면 넘어짐·휘두르기로 보고 처음부터)
 *
 * 2026-12-04 실측: 일부러 두 번 돌리면 반 바퀴 4개가 약 0.5초 안에 끝나고, 최고 회전은 16~31rad/s인데
 * 돌아오는 쪽(특히 마지막)이 8~14rad/s로 약하다. 그래서 하나하나는 낮게, 평균은 높게, 시간은 짧게 잡는다.
 * 3rad/s 하나만 보면 느슨하게 돌려도 꺼졌고, 반 바퀴마다 18rad/s면 3~4번에 한 번만 됐다.
 * 축은 워치 모델마다 달라서 정하지 않고, 처음 돌림의 축을 따라간다.
 *
 * @param onHalfTurn 반 바퀴가 끝날 때마다 (축 0=x·1=y·2=z, 방향 +, 최고 회전 rad/s). 개발자 모드 기록용
 */
class WristTwistDetector(
    private val minRadS: Float = 3f,
    private val turnRadS: Float = 7f,
    private val meanRadS: Float = 15f,
    private val dominance: Float = 0.7f,
    private val requiredTurns: Int = 4,
    private val windowMs: Long = 1000,
    private val onHalfTurn: ((axis: Int, positive: Boolean, maxRadS: Float) -> Unit)? = null,
) {
    init {
        require(turnRadS >= minRadS) { "turnRadS는 minRadS 이상이어야 한다" }
    }

    /** 끝난 반 바퀴 하나 */
    private data class Turn(val startMs: Long, val axis: Int, val positive: Boolean, val maxRadS: Float)

    // ── 상태 ──

    /** 이어지고 있는 반 바퀴들 (최대 [requiredTurns]개) */
    private val turns = ArrayDeque<Turn>()

    // 지금 반 바퀴
    private var inTurn = false
    private var turnStart = 0L
    private var turnAxis = 0
    private var turnPositive = false
    private var turnMax = 0f

    /** 지금까지 이어진 반 바퀴 수 (테스트·기록용) */
    val turnCount: Int get() = turns.size

    // ── 공개 API ──

    /** 처음부터 다시 (물어보기가 끝났을 때) */
    fun reset() {
        turns.clear()
        inTurn = false
        turnMax = 0f
    }

    /** @return 이번 샘플에서 "두 번 돌리기"가 끝났으면 true (마지막 반 바퀴가 끝나야 판단한다) */
    fun onSample(s: SensorSample): Boolean {
        val mag = s.gyroMagnitude()
        // 회전이 충분히 느려지면 반 바퀴가 끝난 것으로 본다
        if (mag < minRadS / 2) return endTurn()
        if (mag < minRadS) return false
        val w = floatArrayOf(s.gx, s.gy, s.gz)
        val axis = w.indices.maxBy { abs(w[it]) }
        if (abs(w[axis]) / mag < dominance) return false
        val positive = w[axis] > 0
        var done = false
        // 빠르게 비틀면 방향이 바뀌는 사이에 느려지는 샘플이 없을 수 있다(50Hz). 방향이 뒤집히면 새 반 바퀴
        if (!inTurn || turnAxis != axis || turnPositive != positive) {
            done = endTurn()
            inTurn = true
            turnStart = s.timestampMs
            turnAxis = axis
            turnPositive = positive
            turnMax = 0f
        }
        turnMax = max(turnMax, mag)
        return done
    }

    // ── 내부 계산 ──

    /** 반 바퀴가 끝났다. 이어 붙이고, 넷이 차면 판단한다 */
    private fun endTurn(): Boolean {
        if (!inTurn) return false
        inTurn = false
        val turn = Turn(turnStart, turnAxis, turnPositive, turnMax)
        onHalfTurn?.invoke(turn.axis, turn.positive, turn.maxRadS)
        val prev = turns.lastOrNull()
        // 세게 비트는 사이에 다른 축으로 잠깐 흔들린 것([meanRadS]보다 약함)은 건너뛴다.
        // 2026-12-07 실측: x축 33.5 → 20.1 → (z축 7.6) → 25.2 → 21.0에서 z축 하나 때문에 취소가 안 됐다
        if (prev != null && prev.axis != turn.axis && turn.maxRadS < meanRadS) return false
        // 약하거나, 다른 축이거나, 같은 방향으로 또 돌면 새로 센다 (번갈아 돌아야 비틀기)
        if (turn.maxRadS < turnRadS || (prev != null && (prev.axis != turn.axis || prev.positive == turn.positive))) {
            turns.clear()
            if (turn.maxRadS < turnRadS) return false
        }
        turns.addLast(turn)
        while (turns.size > requiredTurns) turns.removeFirst()
        if (turns.size < requiredTurns) return false
        if (turn.startMs - turns.first().startMs > windowMs) return false
        if (turns.map { it.maxRadS }.average() < meanRadS) return false
        reset()
        return true
    }
}
