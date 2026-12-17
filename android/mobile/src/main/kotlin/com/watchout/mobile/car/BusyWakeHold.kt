// 로봇카가 일하는 동안만 폰 CPU를 깨워 두는 규칙 (#260). 쥐기·놓기는 부르는 쪽이 넣는다 (안드로이드 없이 시험).
package com.watchout.mobile.car

import android.os.SystemClock
import com.watchout.gesture.CarProtocol

/**
 * 로봇카가 일하는 동안만 폰을 깨워 둔다 (#260).
 *
 * 화면이 꺼진 폰이 잠들면(Doze) 포그라운드 서비스여도 CPU가 멈춰 [CarLink]의 1초 확인 편지가 끊긴다.
 * 차는 편지가 8초(#298) 안 오면 "폰과 끊김"으로 하던 일을 멈춘다(`car/link_guard.py`). 집에 가거나 낙상을 확인하는 중에
 * 차가 서 버리지 않게, 그동안만 부분 wakelock(화면은 꺼진 채 CPU만)을 쥔다.
 * 같은 동안 와이파이 절전도 끈다(#298, [WifiAwake]): CPU가 깨어 있어도 와이파이 절전이면 편지가 1~5초씩 늦게 닿았다.
 *
 * - 로봇카 status가 한가하지 않으면([CarProtocol.isCarFree]가 false: moving·checking 등) [BUSY_MS] 동안 쥔다.
 *   일하는 동안 status가 올 때마다 다시 늘린다. 한가해지면(idle·arrived·stopped 등) 바로 놓는다.
 * - 명령을 보낸 직후에는 차의 "moving"이 오기 전에 잠들 수 있어 [COMMAND_MS]만 쥔다 (멈춤은 쥐지 않는다).
 * - 연결이 끊기거나 서비스가 끝나면 놓는다 ([drop]). 확인 편지가 어차피 못 가니 쥐어 봐야 배터리만 쓴다.
 * - 쥐는 시간은 늘 상한이 있다(안드로이드 timeout). status가 끊겨 놓지 못해도 저절로 풀린다.
 *
 * - 로봇카를 맡고 있는 동안 내내 깨워 두기([keepAwake], 2026-12-17 사용자 결정: 폰 화면이 꺼져도 연결이 끊기지 않게).
 *   쉬는 동안 화면이 꺼지면 폰이 잠들어 편지가 멈췄고, 차는 8초 뒤 "폰과 끊김", 다시 10초 뒤 혼자 집으로 갔다.
 *   부르는 쪽이 [STAY_RENEW_MS]마다 부르고, 그동안은 한가해져도·연결이 끊겨도(다시 붙는 중) 놓지 않는다.
 *   서비스가 끝날 때(끊기·로그아웃 아님, 사용자가 연결 끊기) [stop]으로만 놓는다. 대신 배터리를 더 쓴다.
 *
 * 쥐어 둔 시간보다 짧게 다시 쥐지는 않는다 (명령 15초가 일하는 동안의 5분을 줄이지 않게).
 * 여러 스레드(통신 스레드·워치 리스너)에서 부르므로 동기화한다.
 *
 * @param acquire 주어진 ms 동안 쥔다 (이미 쥐었으면 그 시간으로 바꾼다, 참조 세기 없음)
 * @param release 놓는다 (쥐지 않았으면 아무것도 안 함)
 */
class BusyWakeHold(
    private val acquire: (Long) -> Unit,
    private val release: () -> Unit,
    private val clock: () -> Long = SystemClock::elapsedRealtime,
) {
    /** 지금 쥔 것이 풀리는 시각. 안 쥐었으면 null */
    private var heldUntil: Long? = null

    /** [keepAwake] 중이면 true: 한가해져도·끊겨도 놓지 않는다 */
    private var stayAwake = false

    /** 지금 쥐고 있나 (시험·기록용) */
    val isHeld: Boolean
        @Synchronized get() = heldUntil?.let { it > clock() } ?: false

    /** 로봇카 status의 state를 받았다 */
    @Synchronized
    fun onCarState(state: String?) {
        if (CarProtocol.isCarFree(state)) drop() else hold(BUSY_MS)
    }

    /** 로봇카에 (멈춤이 아닌) 명령·낙상 의심을 보냈다 */
    @Synchronized
    fun onCommandSent() = hold(COMMAND_MS)

    /** 로봇카를 맡고 있는 동안 내내 깨워 둔다. [STAY_RENEW_MS]마다 불러 이어 쥔다 */
    @Synchronized
    fun keepAwake() {
        stayAwake = true
        hold(STAY_MS)
    }

    /** 놓는다: 한가해짐·연결 끊김. [keepAwake] 중이면 놓지 않는다 */
    @Synchronized
    fun drop() {
        if (stayAwake) return
        releaseNow()
    }

    /** 서비스 끝: [keepAwake]도 끝내고 놓는다 */
    @Synchronized
    fun stop() {
        stayAwake = false
        releaseNow()
    }

    private fun releaseNow() {
        if (heldUntil == null) return
        heldUntil = null
        release()
    }

    private fun hold(ms: Long) {
        val now = clock()
        val until = now + ms
        val current = heldUntil
        if (current != null && current >= until) return // 이미 더 오래 쥐고 있다
        heldUntil = until
        acquire(ms)
    }

    companion object {
        /**
         * 일하는 동안 한 번에 쥐는 시간. 집 가기(최대 180초)·낙상 확인(최대 180초)보다 길고,
         * status가 끊겨도 5분 뒤에는 저절로 풀린다
         */
        const val BUSY_MS = 5 * 60_000L

        /** 명령을 보낸 뒤 차의 첫 status를 기다리는 동안 쥐는 시간 */
        const val COMMAND_MS = 15_000L

        /** [keepAwake] 한 번에 쥐는 시간. 이어 쥐기가 멈춰도(서비스가 죽음) 이 뒤에는 저절로 풀린다 */
        const val STAY_MS = 10 * 60_000L

        /** [keepAwake]를 다시 부르는 간격 ([STAY_MS]보다 넉넉히 짧게) */
        const val STAY_RENEW_MS = 60_000L
    }
}
