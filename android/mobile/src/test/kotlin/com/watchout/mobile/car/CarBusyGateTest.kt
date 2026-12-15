// 일하는 중 새 명령 막기 시험 (2026-12-15): 가져오기 도중 이리 와가 끼어들지 않게.
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertFalse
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
}
