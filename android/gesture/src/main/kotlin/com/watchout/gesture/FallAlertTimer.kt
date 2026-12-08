// 낙상 의심 뒤 "괜찮으세요?" 10초 카운트다운과 취소 판정 (#45, CLAUDE.md "괜찮아요 취소").
// 시각을 밖에서 받아 계산만 한다. 진동·화면은 워치 FallFlow가 맡는다.
package com.watchout.gesture

/**
 * "괜찮으세요?" 10초 취소 판정.
 *
 * 낙상 의심이 나오면 [start]로 카운트다운을 시작한다. 10초 안에 [cancel]하면 알리지 않는다.
 * 10초가 지나면 [tick]이 [Phase.SEND]를 한 번 돌려주고, 그때 로봇카에 알린다.
 */
class FallAlertTimer(private val countdownMs: Long = 10_000) {

    enum class Phase { IDLE, COUNTDOWN, CANCELLED, SEND }

    // ── 상태 ──

    var phase = Phase.IDLE
        private set
    private var startedMs = 0L

    // ── 공개 API ──

    fun start(nowMs: Long) {
        if (phase == Phase.COUNTDOWN) return // 이미 묻는 중이면 다시 시작하지 않는다
        phase = Phase.COUNTDOWN
        startedMs = nowMs
    }

    /** 사용자가 "괜찮아요"를 눌렀다. 카운트다운 중일 때만 취소된다. */
    fun cancel(): Boolean {
        if (phase != Phase.COUNTDOWN) return false
        phase = Phase.CANCELLED
        return true
    }

    /** 남은 시간(초, 올림). 카운트다운 중이 아니면 0 */
    fun secondsLeft(nowMs: Long): Int =
        if (phase != Phase.COUNTDOWN) 0 else ((countdownMs - (nowMs - startedMs) + 999) / 1000).toInt().coerceAtLeast(0)

    /** 시간을 흘려보낸다. 10초가 지나는 순간 한 번만 [Phase.SEND]를 돌려준다. */
    fun tick(nowMs: Long): Phase {
        if (phase == Phase.COUNTDOWN && nowMs - startedMs >= countdownMs) {
            phase = Phase.SEND
            return Phase.SEND
        }
        return phase
    }

    fun reset() { phase = Phase.IDLE }
}
