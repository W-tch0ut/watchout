package com.watchout.mobile.car

import com.watchout.gesture.LinkState
import com.watchout.mobile.car.LinkTrouble.Action
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

/** 로봇카 연결 실패 알림 (#138): 가짜 시각(ms)을 넣어 판단만 본다 */
class LinkTroubleTest {

    private val trouble = LinkTrouble(graceMs = 20_000)

    @Test
    fun `잠깐 끊겼다 바로 붙으면 알리지 않는다`() {
        assertEquals(Action.NONE, trouble.onState(LinkState.CONNECTING, 0))
        assertEquals(Action.NONE, trouble.check(10_000))
        assertEquals(Action.NONE, trouble.onState(LinkState.CONNECTED, 12_000))
        assertEquals(Action.NONE, trouble.check(40_000))
    }

    @Test
    fun `20초 넘게 연결이 안 되면 한 번만 알린다`() {
        trouble.onState(LinkState.CONNECTING, 0)
        trouble.onState(LinkState.ERROR, 5_000) // 다시 시도마다 ERROR가 와도 시작 시각은 그대로

        assertEquals(Action.SHOW, trouble.check(20_000))
        assertEquals(Action.NONE, trouble.check(25_000))
        assertEquals(Action.NONE, trouble.onState(LinkState.ERROR, 30_000))
    }

    @Test
    fun `연결되면 알림을 지우고 다음 문제를 다시 알린다`() {
        trouble.onState(LinkState.ERROR, 0)
        trouble.check(20_000)

        assertEquals(Action.HIDE, trouble.onState(LinkState.CONNECTED, 21_000))

        trouble.onState(LinkState.ERROR, 50_000)
        assertEquals(Action.NONE, trouble.check(60_000))
        assertEquals(Action.SHOW, trouble.check(70_000))
    }

    @Test
    fun `연결을 끄면 알림을 지운다`() {
        trouble.onState(LinkState.ERROR, 0)
        trouble.check(20_000)

        assertEquals(Action.HIDE, trouble.onState(LinkState.OFF, 22_000))
        assertEquals(Action.NONE, trouble.check(60_000))
    }

    @Test
    fun `다시 시도를 누르면 알림을 지우고 다시 기다린다`() {
        trouble.onState(LinkState.ERROR, 0)
        trouble.check(20_000)

        assertEquals(Action.HIDE, trouble.onRetry(30_000))
        assertEquals(Action.NONE, trouble.check(45_000))
        assertEquals(Action.SHOW, trouble.check(50_000))
    }
}
