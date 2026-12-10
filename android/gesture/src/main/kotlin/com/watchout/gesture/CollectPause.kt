// 데이터 모으기(#236) 동안 실제 워치 앱의 감지를 쉬는 시간 계산. 도구 앱이 "언제까지 쉬어 줘"를 보내면
// 실제 앱이 이 값으로 제스처·낙상 감지를 쉰다. 받은 값은 믿지 않고 최대 3시간으로 자른다 (안드로이드 없이 PC 테스트).
package com.watchout.gesture

/**
 * 감지를 언제까지 쉬나 ([untilMs], 벽시계 epoch ms. 0이면 쉬지 않음). 값만 들고 바뀌지 않아서 여러 스레드가 같이 읽어도 된다.
 *
 * - [pause]: 받은 "언제까지"를 지금 기준으로 자른다. 이미 지난 값이면 무시(그대로), [MAX_PAUSE_MS]보다 멀면 지금 + 3시간.
 * - [resume]: 바로 다시 감지.
 * - [restore]: 저장해 둔 값을 다시 읽을 때. 시계가 뒤로 갔으면(3시간보다 멀면) 지금 + 3시간으로 자른다.
 * - 시간이 지나면 [isPaused]가 저절로 false가 된다 (따로 "다시 켜기"를 받지 않아도 감지가 돌아온다).
 */
data class CollectPause(val untilMs: Long = 0L) {

    /** 지금 쉬는 중인가 */
    fun isPaused(nowMs: Long): Boolean = nowMs < untilMs

    /** 쉬는 시간이 얼마나 남았나 (쉬지 않으면 0) */
    fun remainingMs(nowMs: Long): Long = (untilMs - nowMs).coerceAtLeast(0L)

    /** [requestedUntilMs]까지 쉬기. 지난 값이면 그대로 두고, 너무 멀면 지금 + [MAX_PAUSE_MS]로 자른다 */
    fun pause(nowMs: Long, requestedUntilMs: Long): CollectPause {
        if (requestedUntilMs <= nowMs) return this
        return CollectPause(requestedUntilMs.coerceAtMost(nowMs + MAX_PAUSE_MS))
    }

    /** 바로 다시 감지 */
    fun resume(): CollectPause = NONE

    companion object {
        /** 한 번에 쉬는 가장 긴 시간: 3시간. 도구 앱이 끝을 못 알려도(앱이 죽음 등) 이 뒤에는 감지가 돌아온다 */
        const val MAX_PAUSE_MS = 3 * 60 * 60 * 1000L

        /** 쉬지 않음 */
        val NONE = CollectPause(0L)

        /** 저장해 둔 [savedUntilMs]를 다시 읽는다. 지났으면 [NONE], 지금 + 3시간보다 멀면 거기까지로 자른다 */
        fun restore(nowMs: Long, savedUntilMs: Long): CollectPause = NONE.pause(nowMs, savedUntilMs)
    }
}
