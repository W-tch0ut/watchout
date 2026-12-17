// PhoneBeacon 시험: 폰 빛 신호를 켜고 끄는 규칙 (#148·#153·#157).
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
    fun `깜빡이는 중 로봇카가 주인 앞이 되면 어떤 명령으로 켰든 끈다 (#297)`() {
        for (cmd in listOf("approach", "grab")) {
            beacon.onCarAtOwner(false)
            beacon.onCommandSent(cmd, watchGotIt = false)
            assertTrue(beacon.active.value)
            assertTrue(beacon.onCarAtOwner(true), cmd)
            assertFalse(beacon.active.value)
        }
    }

    @Test
    fun `이미 주인 앞인 채로 켠 이리 와는 주인 앞이라는 말로 끄지 않는다 (차가 다시 찾는 중, #297)`() {
        beacon.onCarAtOwner(true)
        beacon.onCommandSent("approach", watchGotIt = false)
        assertFalse(beacon.onCarAtOwner(true)) // 같은 값이 또 옴 (다른 상태와 함께)
        assertTrue(beacon.active.value)
        // 차가 움직였다가 서면(도착) 그때 끈다
        beacon.onCarState("moving")
        assertTrue(beacon.onCarState("arrived"))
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
    fun `시간이 지나도 저절로 꺼지지 않는다 (#157, 워치도 #172부터 같음)`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        clock += 10 * 60 * 1000L // 10분
        assertNotNull(beacon.frame())
        assertTrue(beacon.active.value)
        clock += 24 * 60 * 60 * 1000L // 하루
        assertNotNull(beacon.frame())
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
    fun `다시 이리 와 하면 도착 판단을 처음부터 다시 본다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        beacon.onCarState("moving")
        beacon.onCommandSent("approach", watchGotIt = false) // 다시 부름
        assertFalse(beacon.onCarState("idle")) // 새로 출발하기 전 상태는 무시
        assertTrue(beacon.active.value)
    }

    @Test
    fun `깜빡임은 1초에 3번을 넘지 않는다`() {
        beacon.onCommandSent("approach", watchGotIt = false)
        val frame = beacon.frame()!!
        // 밝음 한 번 + 어두움 한 번 = 한 번 깜빡임. 반 주기가 1000/(2*3)ms 이상이어야 한다
        assertTrue(frame.msUntilChange * 2 * BeaconBlinker.MAX_FLASHES_PER_SECOND >= 1000)
    }
}
