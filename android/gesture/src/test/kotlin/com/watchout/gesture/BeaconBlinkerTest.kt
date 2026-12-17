// BeaconBlinker 테스트: 250ms 깜빡임, 1초 3번 상한, 로봇카 도착하면 끄기(#105), 시간으로 안 끄기(#157·#172),
// 연결 안 됐으면 안 켜기·연결 끊기면 끄기·화면 끄면 끄기(#242).
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class BeaconBlinkerTest {
    private val t0 = 1_000_000L

    @Test
    fun `처음엔 꺼져 있다`() {
        val b = BeaconBlinker()
        assertFalse(b.active)
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0))
        assertNull(b.msUntilChange(t0))
        assertEquals(0, b.secondsLeft(t0))
    }

    @Test
    fun `250ms마다 밝음과 어두움이 바뀐다 (1초에 2번)`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertEquals(BeaconBlinker.Light.BRIGHT, b.tick(t0))
        assertEquals(BeaconBlinker.Light.BRIGHT, b.tick(t0 + 249))
        assertEquals(BeaconBlinker.Light.DARK, b.tick(t0 + 250))
        assertEquals(BeaconBlinker.Light.DARK, b.tick(t0 + 499))
        assertEquals(BeaconBlinker.Light.BRIGHT, b.tick(t0 + 500))
        assertEquals(BeaconBlinker.Light.DARK, b.tick(t0 + 750))
    }

    @Test
    fun `다음에 바뀔 때까지 남은 시간을 알려준다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertEquals(250L, b.msUntilChange(t0))
        assertEquals(150L, b.msUntilChange(t0 + 100))
        assertEquals(250L, b.msUntilChange(t0 + 250))
    }

    @Test
    fun `시간 끝을 주면 그 시간이 지나 저절로 꺼진다`() {
        val b = BeaconBlinker(maxDurationMs = 20_000)
        b.start(t0)
        assertEquals(20, b.secondsLeft(t0))
        assertEquals(1, b.secondsLeft(t0 + 19_001))
        assertNotEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 19_999))
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 20_000))
        assertFalse(b.active)
        assertEquals(0, b.secondsLeft(t0 + 20_000))
    }

    @Test
    fun `마지막 깜빡임은 20초에 딱 맞춰 끝난다`() {
        // 반주기(250ms)로 나누어떨어지지 않는 길이라도 끝나는 시각을 넘겨서 기다리지 않는다
        val b = BeaconBlinker(maxDurationMs = 1_100)
        b.start(t0)
        assertEquals(100L, b.msUntilChange(t0 + 1_000))
        assertEquals(0L, b.msUntilChange(t0 + 1_100))
    }

    @Test
    fun `멈추면 바로 꺼지고, 이미 꺼져 있으면 false`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertTrue(b.stop())
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 10))
        assertFalse(b.stop())
    }

    @Test
    fun `깜빡이는 중에 다시 시작하면 처음부터 다시 센다`() {
        val b = BeaconBlinker(maxDurationMs = 20_000)
        b.start(t0)
        b.start(t0 + 15_000)
        assertEquals(20, b.secondsLeft(t0 + 15_000))
        assertEquals(BeaconBlinker.Light.BRIGHT, b.tick(t0 + 15_000))
        assertNotEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 30_000))
    }

    @Test
    fun `1초에 3번보다 빠른 깜빡임은 만들 수 없다 (광과민성)`() {
        assertThrows(IllegalArgumentException::class.java) { BeaconBlinker(halfPeriodMs = 100) }
        assertThrows(IllegalArgumentException::class.java) { BeaconBlinker(halfPeriodMs = 166) }
        BeaconBlinker(halfPeriodMs = 167) // 1초에 약 2.99번: 허용
    }

    @Test
    fun `최대 시간은 0보다 커야 한다`() {
        assertThrows(IllegalArgumentException::class.java) { BeaconBlinker(maxDurationMs = 0) }
    }

    @Test
    fun `이리 와만 빛을 켜고, 다른 명령은 빛을 끈다`() {
        assertTrue(BeaconBlinker.startsFor(CarCommand.APPROACH.wireCmd))
        assertFalse(BeaconBlinker.startsFor(CarCommand.GO_HOME.wireCmd))
        // 가져오기도 주인을 찾아야 해서 켠다 (2026-12-15 사용자 결정)
        assertTrue(BeaconBlinker.startsFor(CarCommand.GRAB_CUP.wireCmd))
        assertFalse(BeaconBlinker.stopsFor(CarCommand.GRAB_REMOTE.wireCmd))
        assertFalse(BeaconBlinker.startsFor(null))

        assertTrue(BeaconBlinker.stopsFor(CarCommand.STOP.wireCmd))
        assertTrue(BeaconBlinker.stopsFor(CarCommand.TURN_LEFT.wireCmd))
        assertFalse(BeaconBlinker.stopsFor(CarCommand.APPROACH.wireCmd))
        assertFalse(BeaconBlinker.stopsFor(null))
    }

    @Test
    fun `명령 JSON에서 명령 이름을 꺼낸다 (음성 명령용)`() {
        assertEquals("approach", BeaconBlinker.wireCmdOf("""{"cmd":"approach","target":"user","source":"voice","ts":1}"""))
        assertEquals("stop", BeaconBlinker.wireCmdOf("""{"cmd":"stop"}"""))
        assertNull(BeaconBlinker.wireCmdOf("""{"target":"user"}"""))
        assertNull(BeaconBlinker.wireCmdOf("이상한 글자"))
    }

    // ── 로봇카가 도착하면 끄기 (#105) ──

    @Test
    fun `로봇카가 움직였다가 멈추면 끈다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarState("moving"))
        assertTrue(b.active)
        assertTrue(b.onCarState("idle"))
        assertFalse(b.active)
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 5_000))
    }

    @Test
    fun `로봇카가 도착(arrived)이나 장애물 멈춤(stopped)을 알려도 끈다 (#68 상태 이름)`() {
        for (end in listOf("arrived", "stopped", "not_found")) {
            val b = BeaconBlinker()
            b.start(t0)
            assertFalse(b.onCarState("moving"))
            assertTrue(b.onCarState(end), end)
        }
    }

    @Test
    fun `시작 직후의 arrived는 지난번 도착이라 무시한다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarState("arrived"))
        assertTrue(b.active)
    }

    @Test
    fun `시작 직후의 idle은 출발 전이라 무시한다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarState("idle"))
        assertTrue(b.active)
        // 그 뒤 출발했다가 멈추면 끈다
        assertFalse(b.onCarState("moving"))
        assertTrue(b.onCarState("idle"))
    }

    @Test
    fun `idle이 아닌 상태는 모두 움직이는 것으로 본다 (앞으로 생길 상태 포함)`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarState("searching"))
        assertTrue(b.onCarState("idle"))
    }

    @Test
    fun `로봇카 상태를 모르면 아무것도 하지 않는다 (옛 폰 앱)`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarState(null))
        assertFalse(b.onCarState(null))
        assertTrue(b.active)
    }

    @Test
    fun `꺼져 있을 때는 로봇카 상태를 무시한다`() {
        val b = BeaconBlinker()
        assertFalse(b.onCarState("moving"))
        assertFalse(b.onCarState("idle"))
        assertFalse(b.active)
    }

    @Test
    fun `다시 시작하면 움직였던 기록도 지운다`() {
        val b = BeaconBlinker()
        b.start(t0)
        b.onCarState("moving")
        b.start(t0 + 3_000) // "이리 와"를 또 보냄
        assertFalse(b.onCarState("idle")) // 새 출발 전의 idle
        assertTrue(b.active)
    }

    // ── 시간으로 꺼지지 않음 (워치 #172, 폰 #157) ──

    @Test
    fun `기본은 끝나는 시간 없음이라 하루가 지나도 계속 깜빡인다 (#215)`() {
        val b = BeaconBlinker()
        b.start(t0)
        val day = 24 * 60 * 60 * 1000L

        // 250ms마다 밝음·어두움이 바뀌는 규칙은 그대로
        assertEquals(BeaconBlinker.Light.BRIGHT, b.tick(t0 + day))
        assertEquals(BeaconBlinker.Light.DARK, b.tick(t0 + day + 250))
        assertTrue(b.active)
        assertEquals(250L, b.msUntilChange(t0 + day))
        assertNull(b.secondsLeft(t0 + day), "끝나는 시간이 없으면 남은 초도 없다")
    }

    @Test
    fun `끝나는 시간 없음이어도 로봇카 도착과 멈춤으로는 꺼진다`() {
        val arrive = BeaconBlinker()
        arrive.start(t0)
        arrive.onCarState("moving")
        assertTrue(arrive.onCarState("arrived"))
        assertEquals(BeaconBlinker.Light.OFF, arrive.tick(t0 + 1_000))

        val tap = BeaconBlinker()
        tap.start(t0)
        assertTrue(tap.stop())
        assertNull(tap.msUntilChange(t0 + 1_000))
    }

    // ── 로봇카 연결·화면 끄기 (#242) ──

    @Test
    fun `워치가 보낸 이리 와는 로봇카에 연결됐을 때만 켠다`() {
        assertEquals(BeaconBlinker.WatchSend.START, BeaconBlinker.forWatchCommand("approach", carConnected = true))
        assertEquals(BeaconBlinker.WatchSend.NOT_CONNECTED, BeaconBlinker.forWatchCommand("approach", carConnected = false))
    }

    // ── 주인 앞이면 가져와·물어와 빛 생략 (#297) ──

    @Test
    fun `로봇카가 주인 앞이면 워치가 보낸 가져와·물어와는 빛을 켜지 않는다 (#297)`() {
        val grab = CarCommand.GRAB_REMOTE.wireCmd // 🐶 물어와도 grab이다
        assertEquals(BeaconBlinker.WatchSend.AT_OWNER, BeaconBlinker.forWatchCommand(grab, carConnected = true, carAtOwner = true))
        assertEquals(BeaconBlinker.WatchSend.START, BeaconBlinker.forWatchCommand(grab, carConnected = true, carAtOwner = false))
        // 연결이 안 됐으면 주인 앞보다 "연결 안 됨"을 먼저 알린다 (워치가 긴 진동으로 알려 준다)
        assertEquals(BeaconBlinker.WatchSend.NOT_CONNECTED, BeaconBlinker.forWatchCommand(grab, carConnected = false, carAtOwner = true))
    }

    @Test
    fun `깜빡이는 중 주인 앞이 된 순간에만 끈다 (#297)`() {
        val b = BeaconBlinker()
        assertFalse(b.onCarAtOwner(atOwner = true, wasAtOwner = false)) // 깜빡이지 않으면 아무것도 안 함
        b.start(0)
        assertFalse(b.onCarAtOwner(atOwner = false, wasAtOwner = false)) // 아직 주인 앞 아님
        assertFalse(b.onCarAtOwner(atOwner = true, wasAtOwner = true)) // 이미 주인 앞이었음 (이리 와로 다시 찾는 중)
        assertTrue(b.active)
        assertTrue(b.onCarAtOwner(atOwner = true, wasAtOwner = false)) // 주인 앞이 됨 → 끔
        assertFalse(b.active)
        assertEquals(BeaconBlinker.Light.OFF, b.tick(10))
    }

    @Test
    fun `이리 와는 주인 앞이어도 빛을 켠다 (사용자가 일부러 다시 부른 것, #297)`() {
        assertEquals(BeaconBlinker.WatchSend.START, BeaconBlinker.forWatchCommand("approach", carConnected = true, carAtOwner = true))
        assertTrue(BeaconBlinker.startsFor("approach", carAtOwner = true))
        assertFalse(BeaconBlinker.startsFor("grab", carAtOwner = true))
        assertTrue(BeaconBlinker.startsFor("grab", carAtOwner = false))
        assertFalse(BeaconBlinker.startsFor("turn", carAtOwner = false))
        // 주인 앞에서 보낸 가져와가 다른 빛을 끄지도 않는다 (끄는 규칙은 그대로)
        assertFalse(BeaconBlinker.stopsFor("grab"))
        assertEquals(BeaconBlinker.WatchSend.STOP, BeaconBlinker.forWatchCommand("stop", carConnected = true, carAtOwner = true))
    }

    @Test
    fun `다른 명령은 연결과 상관없이 끄고, 명령이 없으면 아무것도 안 한다`() {
        assertEquals(BeaconBlinker.WatchSend.STOP, BeaconBlinker.forWatchCommand("stop", carConnected = false))
        assertEquals(BeaconBlinker.WatchSend.STOP, BeaconBlinker.forWatchCommand("turn", carConnected = true))
        assertEquals(BeaconBlinker.WatchSend.NONE, BeaconBlinker.forWatchCommand(null, carConnected = true))
    }

    @Test
    fun `폰이 로봇카 연결을 끊으면 바로 끈다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertTrue(b.onCarLink(LinkState.OFF, t0 + 100))
        assertFalse(b.active)
        assertTrue(b.stoppedByLinkLoss)
    }

    @Test
    fun `연결이 끊긴 채 10초가 지나면 끈다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertFalse(b.onCarLink(LinkState.ERROR, t0 + 1_000))
        assertFalse(b.onCarLink(LinkState.CONNECTING, t0 + 5_000)) // 끊긴 때는 처음 끊긴 때 그대로
        assertNotEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 1_000 + BeaconBlinker.LINK_LOST_GRACE_MS - 1))
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 1_000 + BeaconBlinker.LINK_LOST_GRACE_MS))
        assertFalse(b.active)
        assertTrue(b.stoppedByLinkLoss)
    }

    @Test
    fun `잠깐 끊겼다가 다시 붙으면 계속 깜빡인다`() {
        val b = BeaconBlinker()
        b.start(t0)
        b.onCarLink(LinkState.ERROR, t0 + 1_000)
        assertFalse(b.onCarLink(LinkState.CONNECTED, t0 + 4_000))
        assertNotEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 60_000))
        assertTrue(b.active)
        assertFalse(b.stoppedByLinkLoss)
    }

    @Test
    fun `다시 켜면 끊긴 기록을 지운다`() {
        val b = BeaconBlinker()
        b.start(t0)
        b.onCarLink(LinkState.ERROR, t0)
        b.start(t0 + 5_000)
        assertNotEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 30_000))
    }

    @Test
    fun `꺼져 있을 때는 연결 상태를 무시한다`() {
        val b = BeaconBlinker()
        assertFalse(b.onCarLink(LinkState.OFF, t0))
        assertFalse(b.stoppedByLinkLoss)
    }

    @Test
    fun `깜빡이는 중에 사용자가 화면을 끄면 끈다`() {
        val b = BeaconBlinker()
        b.start(t0)
        assertTrue(b.onScreenOff())
        assertFalse(b.active)
        assertFalse(b.stoppedByLinkLoss)
        assertEquals(BeaconBlinker.Light.OFF, b.tick(t0 + 1_000))
        assertFalse(b.onScreenOff(), "이미 꺼져 있으면 false")
    }

    // ── 되풀이·폰이 막은 명령 (#300) ──

    @Test
    fun `이미 깜빡이는 중에 또 이리 와면 처음부터 다시 세지 않는다`() {
        assertEquals(BeaconBlinker.WatchSend.KEEP, BeaconBlinker.forWatchCommand("approach", carConnected = true, blinking = true))
        assertEquals(BeaconBlinker.WatchSend.NOT_CONNECTED, BeaconBlinker.forWatchCommand("approach", carConnected = false, blinking = true))
        assertEquals(BeaconBlinker.WatchSend.STOP, BeaconBlinker.forWatchCommand("stop", carConnected = true, blinking = true))
    }

    @Test
    fun `폰이 막은 명령으로 켠 빛은 끄고 끈 빛은 다시 켠다`() {
        val start = BeaconBlinker.WatchSend.START
        val stop = BeaconBlinker.WatchSend.STOP
        assertEquals(BeaconBlinker.BlockedUndo.STOP, BeaconBlinker.undoForBlocked(start, "approach", false, "approach", 300))
        assertEquals(BeaconBlinker.BlockedUndo.RESTART, BeaconBlinker.undoForBlocked(stop, "turn", true, "turn", 300))
    }

    @Test
    fun `폰이 막아도 다른 명령이거나 오래됐거나 바꾼 게 없으면 그대로`() {
        val start = BeaconBlinker.WatchSend.START
        val stop = BeaconBlinker.WatchSend.STOP
        val none = BeaconBlinker.BlockedUndo.NONE
        assertEquals(none, BeaconBlinker.undoForBlocked(start, "approach", false, "turn", 300))
        assertEquals(none, BeaconBlinker.undoForBlocked(start, "approach", false, "approach", BeaconBlinker.UNDO_WINDOW_MS + 1))
        assertEquals(none, BeaconBlinker.undoForBlocked(stop, "turn", false, "turn", 300), "꺼져 있던 빛은 켜지 않는다")
        assertEquals(none, BeaconBlinker.undoForBlocked(BeaconBlinker.WatchSend.KEEP, "approach", true, "approach", 300))
        assertEquals(none, BeaconBlinker.undoForBlocked(null, null, false, "approach", 300))
    }
}
