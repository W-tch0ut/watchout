// 확인 끝나면 집으로 시험 (#275): 낙상 확인 중 거절된 "팔 접고 집으로"를 확인이 끝난 뒤 다시 보내나.
package com.watchout.mobile.emergency

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class GoHomeAfterCheckTest {
    private var now = 0L
    private var sends = 0
    private var connected = true
    private val g = GoHomeAfterCheck(send = { if (connected) sends++; connected }, clock = { now })

    @Test
    fun `확인 중이라 거절되면 기다렸다가 한가해지면 다시 보낸다`() {
        g.start()
        now = 300
        assertEquals(GoHomeAfterCheck.WAITING_LOG, g.onCarState("checking"))
        now = 60_000
        assertNull(g.onCarState("checking")) // 아직 확인 중 (거절 창 밖의 checking은 그냥 진행 상황)
        assertEquals(0, sends)
        assertEquals(GoHomeAfterCheck.RESENT_LOG, g.onCarState("idle"))
        assertEquals(1, sends)
        now = 70_001
        assertNull(g.onCarState("moving")) // 받아들여져 집으로 감 → 잊음
        assertNull(g.onCarState("idle"))
        assertEquals(1, sends)
    }

    @Test
    fun `낙상 확인 결과가 와도 다시 보낸다`() {
        g.start()
        g.onCarState("checking")
        now = 90_000
        assertEquals(GoHomeAfterCheck.RESENT_LOG, g.onCheckDone())
        assertEquals(1, sends)
    }

    @Test
    fun `다시 보낸 것도 거절되면 또 기다린다 - 모두 3번까지`() {
        g.start()
        g.onCarState("checking")
        now = 1_000; g.onCheckDone()
        now = 1_200; assertNull(g.onCarState("checking"))
        assertTrue(g.isWaiting)
        now = 2_000; g.onCarState("idle")
        now = 2_100; g.onCarState("checking")
        now = 3_000; assertNull(g.onCarState("idle")) // 세 번 보냈으니 그만
        assertEquals(2, sends)
        assertFalse(g.isWaiting)
    }

    @Test
    fun `거절 없이 지나가면 다시 보내지 않는다`() {
        g.start()
        now = 500; g.onCarState("moving")
        now = 20_000; g.onCarState("arrived")
        assertNull(g.onCheckDone())
        assertEquals(0, sends)
    }

    @Test
    fun `사람이 다른 명령을 보냈거나 5분이 지나면 잊는다`() {
        g.start(); g.onCarState("checking"); g.cancel()
        assertNull(g.onCarState("idle"))
        g.start(); g.onCarState("checking")
        now = GoHomeAfterCheck.EXPIRE_MS + 1
        assertNull(g.onCarState("idle"))
        assertEquals(0, sends)
    }

    @Test
    fun `다시 보내려는데 연결이 끊겼으면 잊는다`() {
        g.start(); g.onCarState("checking")
        connected = false
        assertNull(g.onCarState("idle"))
        assertFalse(g.isWaiting)
    }
}
