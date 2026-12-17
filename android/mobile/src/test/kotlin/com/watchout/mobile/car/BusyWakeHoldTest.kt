// BusyWakeHold 시험 (#260): 로봇카가 일하는 동안만 폰을 깨워 두는지, 늘 시간 상한이 있는지 본다.
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class BusyWakeHoldTest {
    private var now = 0L
    private val acquired = mutableListOf<Long>()
    private var released = 0
    private val hold = BusyWakeHold(acquire = { acquired += it }, release = { released++ }, clock = { now })

    @Test
    fun `로봇카가 움직이면 쥐고 도착하면 놓는다`() {
        hold.onCarState("moving")
        assertTrue(hold.isHeld)
        assertEquals(listOf(BusyWakeHold.BUSY_MS), acquired)

        hold.onCarState("arrived")
        assertFalse(hold.isHeld)
        assertEquals(1, released)
    }

    @Test
    fun `한가한 상태만 오면 쥐지 않는다`() {
        listOf("idle", "stopped", "arrived", null).forEach(hold::onCarState)
        assertTrue(acquired.isEmpty())
        assertEquals(0, released) // 쥔 적이 없으면 놓지도 않는다
    }

    @Test
    fun `명령을 보내면 잠깐 쥐고, 일하는 동안의 긴 시간을 줄이지 않는다`() {
        hold.onCommandSent()
        assertEquals(listOf(BusyWakeHold.COMMAND_MS), acquired)
        hold.onCarState("moving") // 첫 status → 길게
        now += 1_000
        hold.onCommandSent() // 15초로 줄이지 않는다
        assertEquals(listOf(BusyWakeHold.COMMAND_MS, BusyWakeHold.BUSY_MS), acquired)
    }

    @Test
    fun `일하는 동안 status가 올 때마다 늘리고, 안 오면 시간이 지나 저절로 풀린다`() {
        hold.onCarState("checking")
        now += 60_000
        hold.onCarState("checking")
        assertEquals(listOf(BusyWakeHold.BUSY_MS, BusyWakeHold.BUSY_MS), acquired)
        now += BusyWakeHold.BUSY_MS + 1
        assertFalse(hold.isHeld)
    }

    @Test
    fun `연결이 끊기면 놓는다`() {
        hold.onCarState("moving")
        hold.drop()
        hold.drop()
        assertFalse(hold.isHeld)
        assertEquals(1, released)
    }

    @Test
    fun `내내 깨워 두기 중에는 한가해져도 끊겨도 놓지 않고, 서비스가 끝나야 놓는다`() {
        hold.keepAwake()
        assertEquals(listOf(BusyWakeHold.STAY_MS), acquired)
        hold.onCarState("moving") // 일하는 동안의 5분이 10분을 줄이지 않는다
        hold.onCarState("idle") // 한가해짐
        hold.drop() // 연결 끊김
        assertTrue(hold.isHeld)
        assertEquals(0, released)
        hold.stop()
        assertFalse(hold.isHeld)
        assertEquals(1, released)
    }

    @Test
    fun `내내 깨워 두기는 다시 부를 때마다 이어 쥔다`() {
        hold.keepAwake()
        now += BusyWakeHold.STAY_RENEW_MS
        hold.keepAwake()
        assertEquals(listOf(BusyWakeHold.STAY_MS, BusyWakeHold.STAY_MS), acquired)
        assertTrue(BusyWakeHold.STAY_RENEW_MS < BusyWakeHold.STAY_MS)
    }

    @Test
    fun `멈춘 뒤에는 다시 한가해지면 놓는다`() {
        hold.keepAwake()
        hold.stop()
        hold.onCarState("moving")
        hold.onCarState("idle")
        assertFalse(hold.isHeld)
    }
}
