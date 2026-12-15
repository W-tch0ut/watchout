// ScreenGrace 테스트: 손목 내리며 꺼진 화면을 3초 동안 본 것으로 치기 (화면 볼 때만 제스처).
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ScreenGraceTest {
    @Test
    fun `켜져 있으면 언제든 본 것`() {
        val g = ScreenGrace()
        g.onScreen(true, 0)
        assertTrue(g.seen(100_000))
    }

    @Test
    fun `꺼진 뒤 3초까지는 본 것, 그 뒤는 아님`() {
        val g = ScreenGrace()
        g.onScreen(true, 0)
        g.onScreen(false, 10_000)
        assertTrue(g.seen(10_000))
        assertTrue(g.seen(13_000))
        assertFalse(g.seen(13_001))
    }

    @Test
    fun `처음부터 꺼져 있으면 보지 않은 것`() {
        val g = ScreenGrace()
        g.onScreen(false, 0)
        assertFalse(g.seen(0))
        g.onScreen(false, 5_000)
        assertFalse(g.seen(5_000))
    }

    @Test
    fun `꺼짐 소식이 또 와도 처음 꺼진 때부터 센다`() {
        val g = ScreenGrace()
        g.onScreen(true, 0)
        g.onScreen(false, 1_000)
        g.onScreen(false, 3_500)
        assertFalse(g.seen(4_500))
    }

    @Test
    fun `다시 켜졌다 꺼지면 새로 센다`() {
        val g = ScreenGrace()
        g.onScreen(false, 0)
        g.onScreen(true, 10_000)
        g.onScreen(false, 11_000)
        assertTrue(g.seen(13_500))
    }

    @Test
    fun `아무것도 안 알렸으면 켜진 것`() {
        assertTrue(ScreenGrace().seen(0))
    }

    @Test
    fun `음수 시간은 거절`() {
        assertThrows(IllegalArgumentException::class.java) { ScreenGrace(-1) }
    }
}
