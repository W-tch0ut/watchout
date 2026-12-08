// 로봇카가 바쁠 때 온 "보러 오기"(source check)를 2분까지 들고 있다가 한가해지면 꺼내 주는 줄 (#141).
// 시각은 밖에서 넣어 기기 없이 시험한다.
package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol

/**
 * 로봇카가 바쁠 때 온 "보러 오기"(source "check", #141)를 버리지 않고 **[waitMs]까지 기다렸다가** 보낸다.
 *
 * 로봇카가 하던 일을 마치고 한가해지면([CarProtocol.isCarFree]) 기다리던 것을 꺼내 준다.
 * 기다리는 것은 하나뿐이다. 새로 오면 앞의 것을 바꾼다 (최근 일이 더 중요하다).
 * 시각은 밖에서 넣어 기기 없이 시험한다. 여러 스레드(워치 메시지, 로봇카 메시지)에서 불러도 되게 잠근다.
 */
class CheckInQueue(private val waitMs: Long = DEFAULT_WAIT_MS) {
    private var json: String? = null
    private var until = 0L

    /** 기다리는 것이 있는가 */
    val waiting: Boolean @Synchronized get() = json != null

    /** 로봇카가 바빠서 기다리게 한다 */
    @Synchronized
    fun hold(checkIn: String, nowMs: Long) {
        json = checkIn
        until = nowMs + waitMs
    }

    /**
     * 로봇카 상태가 바뀌었다. 한가해졌고 아직 [waitMs]가 안 지났으면 보낼 메시지를 돌려준다.
     * 시간이 지났으면 null (버리기는 [expire]가 한다).
     */
    @Synchronized
    fun onCarState(state: String?, nowMs: Long): String? {
        val j = json ?: return null
        if (nowMs > until || !CarProtocol.isCarFree(state)) return null
        json = null
        return j
    }

    /** 시간이 지나 버렸으면 true (한 번만) */
    @Synchronized
    fun expire(nowMs: Long): Boolean {
        if (json == null || nowMs <= until) return false
        json = null
        return true
    }

    companion object {
        /** 로봇카가 바쁠 때 "보러 오기"를 기다리는 시간 (CLAUDE.md: 2분) */
        const val DEFAULT_WAIT_MS = 120_000L
    }
}
