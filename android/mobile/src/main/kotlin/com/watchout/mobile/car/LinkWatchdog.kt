// 로봇카 연결이 정말 살아 있는지 판단하는 감시견 (#126).
// 1초 확인 편지·15초 응답 없음·차 프로그램 꺼짐(online:false)을 시각만 받아 판단한다 (안드로이드 없이 시험).
package com.watchout.mobile.car

/**
 * 로봇카 연결이 **정말** 살아 있는지 판단하는 감시견 (#126).
 *
 * MQTT 라이브러리(paho)가 "연결돼 있다"고 해도 실제로는 끊겨 있을 수 있다.
 * 폰이 잠들면 paho의 ping 타이머가 멈추고, Wi-Fi가 흔들리면 폰 쪽에만 연결이 남기도 한다.
 * 그래서 우리가 직접 확인한다.
 *
 * - 폰은 [PING_EVERY_MS]마다 자기한테 확인 편지(ping)를 보낸다. 브로커를 거쳐 돌아오면 [onHeard].
 *   로봇카의 status·낙상 결과도 "들었다"로 친다.
 * - [TIMEOUT_MS] 동안 아무것도 못 들으면 [Verdict.NO_REPLY] → 연결을 새로 만든다.
 * - 차 프로그램이 `online:false`(유언)를 붙였으면 [Verdict.CAR_OFFLINE] → 브로커는 살아 있지만 차가 꺼졌다.
 *   `online` 메시지를 한 번도 못 받았으면(옛날 차 코드) 차는 살아 있다고 본다.
 *
 * 시각(now)은 부르는 쪽이 넣는다. 폰에서는 잠든 시간까지 세는 `SystemClock.elapsedRealtime()`을 쓴다.
 * 그래서 폰이 깨어나 처음 확인할 때 바로 "오래 못 들었다"를 알아챈다. 테스트는 가짜 시각을 넣는다.
 *
 * 여러 스레드(paho 콜백, 확인 타이머)에서 부르므로 모든 함수를 동기화한다.
 */
class LinkWatchdog(private val timeoutMs: Long = TIMEOUT_MS) {

    enum class Verdict {
        /** 아직 연결 전이거나 끊긴 상태 (paho가 다시 연결하는 중) */
        NOT_CONNECTED,

        /** 최근에 들었고, 차 프로그램도 살아 있다 */
        OK,

        /** 연결은 됐다고 하는데 [TIMEOUT_MS] 넘게 아무것도 못 들었다 → 다시 연결해야 한다 */
        NO_REPLY,

        /** 브로커와는 통하는데 차 프로그램이 꺼져 있다 (유언 `online:false`) */
        CAR_OFFLINE,
    }

    /** 마지막으로 무언가 들은 시각. 연결 안 됐으면 null */
    private var heardAt: Long? = null

    /** 차가 붙여 둔 online 값. 아직 못 받았으면 null (모름 = 살아 있다고 본다) */
    private var carOnline: Boolean? = null

    /** 브로커 접속·구독이 끝났다. 지금부터 시간을 잰다. online은 다시 받는다(retained라 곧 온다) */
    @Synchronized
    fun onConnected(now: Long) {
        heardAt = now
        carOnline = null
    }

    @Synchronized
    fun onDisconnected() {
        heardAt = null
    }

    /** 브로커에서 무엇이든 받았다 (ping 되돌아옴, status, 낙상 결과, online). 끊긴 뒤 늦게 온 것은 무시한다 */
    @Synchronized
    fun onHeard(now: Long) {
        if (heardAt != null) heardAt = now
    }

    @Synchronized
    fun onCarOnline(online: Boolean, now: Long) {
        carOnline = online
        onHeard(now)
    }

    @Synchronized
    fun check(now: Long): Verdict {
        val at = heardAt ?: return Verdict.NOT_CONNECTED
        if (now - at > timeoutMs) return Verdict.NO_REPLY
        if (carOnline == false) return Verdict.CAR_OFFLINE
        return Verdict.OK
    }

    companion object {
        /**
         * 확인 편지를 보내는 간격. 차 노드도 이 편지를 듣고 8초 동안 안 오면 하던 동작을 멈춘다 (#298, 전에는 3초)
         * (2026-12-10, `car/link_guard.py`). 편지에 이 간격을 `every_ms`로 적어 보낸다.
         * 폰 쪽 "응답 없음"은 그대로 [TIMEOUT_MS] (다시 연결을 너무 자주 하지 않게)
         */
        const val PING_EVERY_MS = 1_000L

        /** 이만큼 아무것도 못 들으면 응답 없음 (편지가 15통 넘게 안 돌아온 것) */
        const val TIMEOUT_MS = 15_000L
    }
}
