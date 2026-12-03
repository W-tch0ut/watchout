package com.watchout.mobile.car

import com.watchout.gesture.LinkState

/**
 * "로봇카에 연결하지 못했어요 · [다시 시도]" 알림을 언제 띄우고 지울지 정한다 (#138).
 *
 * [CarLink]는 끊기면 5초마다 스스로 다시 시도한다. 잠깐 끊겼다 바로 붙는 일은 흔해서 그때마다 알리면 시끄럽다.
 * 그래서 **[GRACE_MS] 넘게 계속 연결이 안 될 때 한 번만** 알린다. 연결되면 알림을 지우고 다음 문제를 다시 알릴 준비를 한다.
 *
 * 안드로이드에 의존하지 않아서 JUnit으로 시험한다. 시각은 밖에서 넣는다 (잠든 시간까지 세는 시계).
 */
class LinkTrouble(private val graceMs: Long = GRACE_MS) {

    /** 문제가 시작된 시각. 연결돼 있거나 연결을 끈 상태면 null */
    private var troubleSince: Long? = null

    /** 이번 문제를 이미 알렸나 */
    private var shown = false

    /** 할 일 */
    enum class Action { NONE, SHOW, HIDE }

    /** 연결 상태가 바뀔 때 (같은 상태가 다시 와도 된다) */
    fun onState(state: LinkState, nowMs: Long): Action = when (state) {
        LinkState.CONNECTING, LinkState.ERROR -> {
            if (troubleSince == null) troubleSince = nowMs
            check(nowMs)
        }
        LinkState.CONNECTED, LinkState.OFF -> {
            troubleSince = null
            if (shown) {
                shown = false
                Action.HIDE
            } else {
                Action.NONE
            }
        }
    }

    /** 주기적으로 (몇 초마다) 부른다. 문제가 [graceMs]를 넘었으면 처음 한 번만 [Action.SHOW] */
    fun check(nowMs: Long): Action {
        val since = troubleSince ?: return Action.NONE
        if (shown || nowMs - since < graceMs) return Action.NONE
        shown = true
        return Action.SHOW
    }

    /** [다시 시도]를 눌렀을 때: 알림을 지우고, 다시 [graceMs] 동안 기다려 본다 */
    fun onRetry(nowMs: Long): Action {
        troubleSince = nowMs
        return if (shown) {
            shown = false
            Action.HIDE
        } else {
            Action.NONE
        }
    }

    companion object {
        /** 이만큼 계속 연결이 안 되면 알린다. 자동 재시도(5초 간격)가 몇 번 실패할 시간 */
        const val GRACE_MS = 20_000L
    }
}
