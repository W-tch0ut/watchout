// LinkWatchdog 시험: 확인 편지·응답 없음·차 프로그램 꺼짐 판단 (#126).
package com.watchout.mobile.car

import com.watchout.mobile.car.LinkWatchdog.Verdict
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

/** 연결 감시견 (#126): 가짜 시각(ms)을 넣어 판단만 본다 */
class LinkWatchdogTest {

    private val dog = LinkWatchdog(timeoutMs = 15_000)

    @Test
    fun `연결 전에는 판단하지 않는다`() {
        assertEquals(Verdict.NOT_CONNECTED, dog.check(0))
        dog.onHeard(1_000) // 연결 전에 온 것은 무시
        assertEquals(Verdict.NOT_CONNECTED, dog.check(2_000))
    }

    @Test
    fun `확인 편지가 계속 돌아오면 OK`() {
        dog.onConnected(0)
        for (t in 5_000L..60_000L step 5_000L) {
            dog.onHeard(t)
            assertEquals(Verdict.OK, dog.check(t + 100))
        }
    }

    @Test
    fun `15초 넘게 아무것도 못 들으면 응답 없음 - 이슈 126 증상`() {
        dog.onConnected(0)
        dog.onHeard(5_000)
        assertEquals(Verdict.OK, dog.check(20_000)) // 정확히 15초는 아직 OK
        assertEquals(Verdict.NO_REPLY, dog.check(20_001))
    }

    @Test
    fun `폰이 잠들었다 깨어나면 첫 확인에서 바로 알아챈다`() {
        dog.onConnected(0)
        // 화면이 꺼져 5분 동안 타이머가 안 돌았다. 깨어난 뒤 첫 확인
        assertEquals(Verdict.NO_REPLY, dog.check(300_000))
    }

    @Test
    fun `다시 연결되면 시간을 새로 잰다`() {
        dog.onConnected(0)
        assertEquals(Verdict.NO_REPLY, dog.check(30_000))
        dog.onDisconnected()
        assertEquals(Verdict.NOT_CONNECTED, dog.check(31_000))
        dog.onConnected(32_000)
        assertEquals(Verdict.OK, dog.check(40_000))
    }

    @Test
    fun `차 프로그램이 유언을 남기면 차 꺼짐, 다시 켜지면 OK`() {
        dog.onConnected(0)
        dog.onCarOnline(false, 1_000)
        assertEquals(Verdict.CAR_OFFLINE, dog.check(2_000))
        dog.onCarOnline(true, 3_000)
        assertEquals(Verdict.OK, dog.check(4_000))
    }

    @Test
    fun `브로커까지 끊기면 차 꺼짐보다 응답 없음이 먼저다`() {
        // 응답 없음이면 연결을 새로 만들어야 하므로 이쪽을 먼저 알려준다
        dog.onConnected(0)
        dog.onCarOnline(false, 1_000)
        assertEquals(Verdict.NO_REPLY, dog.check(20_000))
    }

    @Test
    fun `online을 한 번도 못 받으면 옛날 차 코드로 보고 살아 있다고 본다`() {
        dog.onConnected(0)
        dog.onHeard(4_000) // status만 오는 차
        assertEquals(Verdict.OK, dog.check(5_000))
    }

    @Test
    fun `다시 연결하면 지난 차 꺼짐은 잊고 online을 다시 받는다`() {
        dog.onConnected(0)
        dog.onCarOnline(false, 1_000)
        dog.onDisconnected()
        dog.onConnected(2_000)
        assertEquals(Verdict.OK, dog.check(3_000))
    }

    @Test
    fun `끊긴 뒤 늦게 도착한 메시지로 살아나지 않는다`() {
        dog.onConnected(0)
        dog.onDisconnected()
        dog.onHeard(1_000)
        dog.onCarOnline(true, 1_000)
        assertEquals(Verdict.NOT_CONNECTED, dog.check(2_000))
    }
}
