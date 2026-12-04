package com.watchout.mobile.car

import com.watchout.gesture.BeaconBlinker
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 폰 빛 신호 (#148): 워치가 없을 때만 켜고, 워치와 같은 규칙으로 깜빡이고 꺼지는지 */
class PhoneBeaconTest {
    private var clock = 1_000L
    private val beacon = PhoneBeacon { clock }

    @Test
    fun `워치가 없으면 이리 와에 폰이 깜빡인다`() {
        assertTrue(beacon.onCommandSent("approach", watchGotIt = false))
        assertTrue(beacon.active.value)
        assertEquals(true, beacon.frame()?.bright) // 밝게 시작
        clock += BeaconBlinker.HALF_PERIOD_MS
        assertEquals(false, beacon.frame()?.bright) // 250ms 뒤 어둡게
    }

    @Test
    fun `워치가 받았으면 폰은 깜빡이지 않는다 (빛이 두 개면 로봇카가 헷갈림)`() {
        assertFalse(beacon.onCommandSent("approach", watchGotIt = true))
        assertFalse(beacon.active.value)
        assertNull(beacon.frame())
    }

    @Test
    fun `깜빡이는 중 워치가 다시 연결돼 받으면 폰은 끈다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        beacon.onCommandSent("approach", watchGotIt = true)
        assertFalse(beacon.active.value)
    }

    @Test
    fun `다른 명령을 보내면 끈다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        beacon.onCommandSent("stop", watchGotIt = false)
        assertFalse(beacon.active.value)
        beacon.onCommandSent("approach", watchGotIt = false)
        beacon.onCommandSent("turn", watchGotIt = false)
        assertFalse(beacon.active.value)
    }

    @Test
    fun `20초 지나면 저절로 꺼진다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        clock += BeaconBlinker.MAX_DURATION_MS - 1
        assertNotNull(beacon.frame())
        assertEquals(1, beacon.frame()?.secondsLeft)
        clock += 1
        assertNull(beacon.frame())
        assertFalse(beacon.active.value)
    }

    @Test
    fun `로봇카가 움직였다가 서면 꺼진다 (출발 전 상태는 무시)`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        assertFalse(beacon.onCarState("idle")) // 아직 출발 전
        assertTrue(beacon.active.value)
        assertFalse(beacon.onCarState("moving"))
        assertTrue(beacon.onCarState("arrived"))
        assertFalse(beacon.active.value)
    }

    @Test
    fun `눌러서 끄기`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        assertTrue(beacon.stop())
        assertFalse(beacon.active.value)
        assertFalse(beacon.stop()) // 이미 꺼짐
    }

    @Test
    fun `다시 이리 와 하면 20초를 처음부터 센다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        clock += 15_000
        beacon.onCommandSent("approach", watchGotIt = false)
        assertEquals(20, beacon.frame()?.secondsLeft)
    }

    @Test
    fun `깜빡임은 1초에 3번을 넘지 않는다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        val frame = beacon.frame()!!
        // 밝음 한 번 + 어두움 한 번 = 한 번 깜빡임. 반 주기가 1000/(2*3)ms 이상이어야 한다
        assertTrue(frame.msUntilChange * 2 * BeaconBlinker.MAX_FLASHES_PER_SECOND >= 1000)
    }

    // ---- 빛 신호 테스트 (#153): 로봇카 명령 없이 깜빡이기만 ----

    @Test
    fun `빛 신호 테스트는 60초 동안 깜빡이고 테스트 표시가 붙는다`() {
        beacon.startTest()
        assertTrue(beacon.active.value)
        val frame = beacon.frame()!!
        assertTrue(frame.test)
        assertEquals(60, frame.secondsLeft)
        clock += BeaconBlinker.TEST_DURATION_MS
        assertNull(beacon.frame())
        assertFalse(beacon.active.value)
    }

    @Test
    fun `빛 신호 테스트는 로봇카 상태로 꺼지지 않는다`() {
        beacon.startTest()
        beacon.onCarState("moving")
        assertFalse(beacon.onCarState("arrived"))
        assertTrue(beacon.active.value)
    }

    @Test
    fun `빛 신호 테스트 중 이리 와를 보내면 보통 빛 신호로 바뀐다`() {
        beacon.startTest()
        beacon.onCommandSent("approach", watchGotIt = false)
        val frame = beacon.frame()!!
        assertFalse(frame.test)
        assertEquals(20, frame.secondsLeft)
    }

    @Test
    fun `빛 신호 테스트도 눌러서 끄거나 다른 명령으로 꺼진다`() {
        beacon.startTest()
        assertTrue(beacon.stop())
        beacon.startTest()
        beacon.onCommandSent("stop", watchGotIt = false)
        assertFalse(beacon.active.value)
    }
}
