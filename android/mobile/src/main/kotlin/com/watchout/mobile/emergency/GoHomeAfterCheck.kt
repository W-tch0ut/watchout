// 낙상 화면 [상황 종료]·[직접 신고] 뒤 "팔 접고 집으로"가 낙상 확인 중이라 거절됐으면, 확인이 끝난 뒤 다시 보낸다 (#275, 2026-12-15 사용자 결정).
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol

/**
 * 차 노드는 낙상 확인 중에 멈춤만 받고, 다른 명령에는 `status` `{"state":"checking","msg":"낙상 확인 중이라 멈춤만 받아요"}`로 답한다.
 * 그러면 확인을 마친 뒤 그 자리에 서 있으므로(자동 집 복귀 꺼짐), 폰이 기억했다가 다시 보낸다.
 *
 * - [start]: 집 가기를 보낸 직후. 그 뒤 [REJECT_WINDOW_MS] 안에 `checking`이 오면 거절된 것으로 본다
 * - 거절된 뒤 로봇카가 한가해지거나([CarProtocol.isCarFree]) 낙상 확인 결과가 오면([onCheckDone]) 다시 보낸다
 * - 다시 보낸 것도 거절되면 또 기다린다 (모두 [MAX_TRIES]번까지). [EXPIRE_MS]가 지나면 잊는다
 * - 거절 없이 [REJECT_WINDOW_MS]가 지나면 받아들여진 것이라 잊는다. 사람이 다른 명령을 보내면 [cancel]
 *
 * @param send "팔 접고 집으로"를 다시 보낸다. 보냈으면 true
 */
class GoHomeAfterCheck(
    private val send: () -> Boolean,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private var armed = false
    private var waiting = false
    private var sentAt = 0L
    private var expiresAt = 0L
    private var tries = 0

    /** 지금 확인이 끝나기를 기다리는 중인가 (시험·화면용) */
    val isWaiting: Boolean @Synchronized get() = armed && waiting

    /** 집 가기를 방금 보냈다 */
    @Synchronized
    fun start() {
        val now = clock()
        armed = true
        waiting = false
        sentAt = now
        expiresAt = now + EXPIRE_MS
        tries = 1
    }

    /** 로봇카 `status`의 state. 다시 보냈으면 최근 일에 남길 한 줄 */
    @Synchronized
    fun onCarState(state: String?): String? {
        if (!armed) return null
        val now = clock()
        if (now > expiresAt) return cancelled()
        return when {
            state == CHECKING && now - sentAt <= REJECT_WINDOW_MS -> {
                waiting = true
                if (tries == 1) WAITING_LOG else null
            }
            waiting && CarProtocol.isCarFree(state) -> resend()
            !waiting && now - sentAt > REJECT_WINDOW_MS -> cancelled() // 거절 없이 지나감 = 받아들여졌다
            else -> null
        }
    }

    /** 낙상 확인 결과(`fall/result`)가 왔다 = 확인이 끝났다 */
    @Synchronized
    fun onCheckDone(): String? = if (armed && waiting && clock() <= expiresAt) resend() else null

    /** 사람이 다른 명령을 보냈다: 그 뒤에 집으로 보내면 안 된다 */
    @Synchronized
    fun cancel() {
        armed = false
        waiting = false
    }

    private fun resend(): String? {
        if (tries >= MAX_TRIES) return cancelled()
        tries++
        waiting = false
        sentAt = clock()
        return if (send()) RESENT_LOG else cancelled()
    }

    private fun cancelled(): String? {
        cancel()
        return null
    }

    companion object {
        private const val CHECKING = "checking"

        /** 보낸 뒤 이 시간 안에 온 `checking`을 거절 답으로 본다 */
        const val REJECT_WINDOW_MS = 10_000L

        /** 낙상 확인은 최대 180초(FallFlow). 넉넉히 5분 기다린다 */
        const val EXPIRE_MS = 5 * 60_000L

        /** 처음 보낸 것까지 모두 몇 번 */
        const val MAX_TRIES = 3

        const val WAITING_LOG = "⏳ 로봇카가 낙상 확인 중이라, 확인이 끝나면 집으로 보낼게요"
        const val RESENT_LOG = "🏠 낙상 확인이 끝나 로봇카를 집으로 보냈어요 (팔 접고)"
    }
}
