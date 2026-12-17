// 일하는 중 새 명령 막기 시험 (2026-12-15): 가져오기 도중 이리 와가 끼어들지 않게.
package com.watchout.mobile.car

import com.watchout.gesture.Json
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CarBusyGateTest {
    private var now = 0L
    private val gate = CarBusyGate { now }
    private val call = """{"cmd":"approach","target":"user","source":"button"}"""

    @Test
    fun `한가하거나 상태를 모르면 다 보낸다`() {
        assertFalse(gate.blocks(call))
        gate.onCarState("idle")
        assertFalse(gate.blocks(call))
        gate.onCarState("arrived")
        assertFalse(gate.blocks(call))
    }

    @Test
    fun `일하는 중에는 이리 와도 가져오기도 재롱도 막는다`() {
        gate.onCarState("moving")
        assertTrue(gate.blocks(call))
        assertTrue(gate.blocks("""{"cmd":"grab","target":"cup"}"""))
        assertTrue(gate.blocks("""{"cmd":"show","name":"dance"}"""))
        assertTrue(gate.blocks("""{"cmd":"go_home"}"""))
        assertTrue(gate.blocks("깨진 글"))
    }

    @Test
    fun `멈춤 강제 정지 조이스틱 팔 접고 집으로는 일하는 중에도 보낸다`() {
        gate.onCarState("checking")
        assertFalse(gate.blocks("""{"cmd":"stop"}"""))
        assertFalse(gate.blocks("""{"cmd":"stop","emergency":true}"""))
        assertFalse(gate.blocks("""{"cmd":"drive","vx":0.1,"vy":0,"wz":0}"""))
        assertFalse(gate.blocks("""{"cmd":"go_home","fold_arm":true}"""))
    }

    @Test
    fun `일이 끝나거나 연결이 바뀌거나 오래되면 다시 보낸다`() {
        gate.onCarState("moving")
        gate.onCarState("idle")
        assertFalse(gate.blocks(call))

        gate.onCarState("moving")
        gate.reset()
        assertFalse(gate.blocks(call))

        gate.onCarState("show")
        now = CarBusyGate.STALE_MS + 1
        assertFalse(gate.blocks(call))
    }

    // ── 물어와 중 (#300) ──

    private val fetch = """{"cmd":"grab","target":"remote","game":"fetch","source":"button","ts":1}"""

    @Test
    fun `물어와를 보낸 뒤에는 차가 idle이어도 이리 와를 막는다`() {
        gate.onSent(fetch)
        gate.onCarState("idle") // 차 노드는 grab을 거절하며 idle을 보낸다
        assertEquals(BusyBlock.FETCH, gate.check(call))
        assertNull(gate.check("""{"cmd":"stop","source":"gesture"}"""))
        assertNull(gate.check("""{"cmd":"drive","vx":0.1,"vy":0,"wz":0}"""))
    }

    @Test
    fun `물어와는 멈춤을 보내면 끝난다`() {
        gate.onSent(fetch)
        gate.onSent("""{"cmd":"stop","emergency":true}""")
        assertNull(gate.check(call))
    }

    @Test
    fun `물어와는 움직였다가 40초 서 있으면 끝난다`() {
        gate.onSent(fetch)
        gate.onCarState("moving")
        assertEquals(BusyBlock.CAR_BUSY, gate.check(call))
        now = 10_000
        gate.onCarState("arrived") // 팔이 잡는 동안 서 있음
        now += CarBusyGate.FETCH_QUIET_MS - 1
        assertEquals(BusyBlock.FETCH, gate.check(call))
        gate.onCarState("moving") // 주인한테 돌아감: 다시 셈
        gate.onCarState("arrived")
        now += CarBusyGate.FETCH_QUIET_MS - 1
        assertEquals(BusyBlock.FETCH, gate.check(call))
        now += 2
        assertNull(gate.check(call))
    }

    @Test
    fun `한 번도 안 움직이면 서 있어도 3분까지 막고 그 뒤엔 보낸다`() {
        gate.onSent(fetch)
        gate.onCarState("idle")
        now = CarBusyGate.FETCH_MAX_MS
        assertEquals(BusyBlock.FETCH, gate.check(call))
        now = CarBusyGate.FETCH_MAX_MS + 1
        assertNull(gate.check(call))
    }

    @Test
    fun `연결이 바뀌어도 물어와는 잊지 않는다`() {
        gate.onSent(fetch)
        gate.reset()
        assertEquals(BusyBlock.FETCH, gate.check(call))
    }

    // ── 같은 명령 되풀이 (#300) ──

    @Test
    fun `같은 명령을 5초 안에 또 보내면 거른다 출처와 시각은 안 본다`() {
        gate.onSent("""{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":1}""")
        now = CarBusyGate.REPEAT_MS
        assertEquals(BusyBlock.REPEAT, gate.check("""{"cmd":"approach","target":"user","source":"button","ts":2}"""))
        assertNull(gate.check("""{"cmd":"turn","angle_deg":90}"""), "다른 명령은 보낸다")
        now = CarBusyGate.REPEAT_MS + 1
        assertNull(gate.check(call))
    }

    @Test
    fun `값이 다르면 같은 명령이 아니다`() {
        gate.onSent("""{"cmd":"turn","angle_deg":90}""")
        assertNull(gate.check("""{"cmd":"turn","angle_deg":-90}"""))
        assertEquals(BusyBlock.REPEAT, gate.check("""{"cmd":"turn","angle_deg":90,"id":"x"}"""))
    }

    @Test
    fun `멈춤과 조이스틱은 되풀이해도 보내고 멈춤을 보내면 되풀이 기억도 지운다`() {
        gate.onSent("""{"cmd":"stop"}""")
        assertNull(gate.check("""{"cmd":"stop"}"""))
        gate.onSent(call)
        gate.onSent("""{"cmd":"drive","vx":0.1,"vy":0,"wz":0}""")
        assertNull(gate.check("""{"cmd":"drive","vx":0.1,"vy":0,"wz":0}"""))
        assertEquals(BusyBlock.REPEAT, gate.check(call), "조이스틱은 되풀이 기억을 바꾸지 않는다")
        gate.onSent("""{"cmd":"stop"}""")
        assertNull(gate.check(call), "멈춘 뒤 다시 부르는 것은 보낸다")
    }

    // ── 물어와 끝을 id로 (#325) ──

    @Test
    fun `물어와에는 id를 붙이고 다른 명령과 이미 id가 있는 물어와는 그대로`() {
        val tagged = gate.tagFetch(fetch)
        val m = Json.parseFlat(tagged)
        assertTrue((m["id"] as String).startsWith("fetch-"))
        assertEquals("fetch", m["game"])
        assertEquals(1L, m["ts"])
        assertEquals(call, gate.tagFetch(call))
        val withId = """{"cmd":"grab","target":"cup","id":"x"}"""
        assertEquals(withId, gate.tagFetch(withId))
    }

    @Test
    fun `차가 그 물어와 id로 한가한 답을 보내면 바로 끝나 집으로를 보낸다`() {
        val sent = gate.tagFetch(fetch)
        val id = Json.parseFlat(sent)["id"] as String
        gate.onSent(sent)
        gate.onCarState("moving", id)
        assertEquals(BusyBlock.CAR_BUSY, gate.check(home))
        gate.onCarState("idle", "other-id") // 도구가 시킨 다른 명령의 답
        assertEquals(BusyBlock.FETCH, gate.check(home))
        gate.onCarState("idle", id) // "인형 물어왔어요"
        assertNull(gate.check(home))
    }

    @Test
    fun `차가 물어와를 바로 거절해도 같은 id의 idle이면 풀린다`() {
        val sent = gate.tagFetch(fetch)
        gate.onSent(sent)
        gate.onCarState("idle", Json.parseFlat(sent)["id"] as String)
        assertNull(gate.check(home))
    }

    private val home = """{"cmd":"go_home","source":"button"}"""
}
