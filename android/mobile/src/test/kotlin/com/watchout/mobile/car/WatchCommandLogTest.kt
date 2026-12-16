// WatchCommandLog 테스트 (#295): 워치에서 온 명령은 기록에 "⌚ 워치"와 손짓·음성·버튼이 드러난다.
package com.watchout.mobile.car

import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class WatchCommandLogTest {

    @Test
    fun `워치 손짓 명령은 손짓 이름과 명령을 남긴다`() {
        val json = CarProtocol.command(CarCommand.APPROACH, CarProtocol.SOURCE_GESTURE, gesture = "부르기", ts = 1L)
        assertEquals("⌚ 워치 손짓 '부르기' → ${CarCommand.APPROACH.label}", WatchCommandLog.describe(json))
    }

    @Test
    fun `워치 음성과 버튼 명령도 워치에서 왔다고 남긴다`() {
        val voice = CarProtocol.command(CarCommand.STOP, CarProtocol.SOURCE_VOICE, gesture = null, ts = 1L)
        val button = CarProtocol.command(CarCommand.APPROACH, CarButtons.SOURCE, gesture = null, ts = 1L)

        assertEquals("⌚ 워치 음성 → 멈춰", WatchCommandLog.describe(voice))
        assertEquals("⌚ 워치 버튼 → ${CarCommand.APPROACH.label}", WatchCommandLog.describe(button))
    }

    @Test
    fun `워치 물어와는 리모컨 가져오기가 아니라 물어와로 남긴다`() {
        val json = CarProtocol.fetchGame(CarButtons.SOURCE, ts = 1L)
        assertEquals("⌚ 워치 버튼 → ${CarButtons.FETCH_GAME.title}", WatchCommandLog.describe(json))
    }

    @Test
    fun `읽을 수 없는 메시지도 예외 없이 워치 명령으로 남긴다`() {
        assertEquals("⌚ 워치 명령", WatchCommandLog.describe("{망가진"))
        assertEquals("⌚ 워치 → dance_party", WatchCommandLog.describe("""{"cmd":"dance_party"}"""))
    }
}
