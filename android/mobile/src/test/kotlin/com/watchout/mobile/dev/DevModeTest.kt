// DevMode 시험: 제목 누르기 안내 문구 (#139).
package com.watchout.mobile.dev

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

/** 개발자 모드 제목 누르기 안내 (#139). 누르는 횟수 세기는 [com.watchout.gesture.TapCounter] 테스트가 본다 */
class DevModeTest {

    @Test
    fun `처음 몇 번은 조용하다`() {
        assertNull(DevMode.tapMessage(left = 6, onNow = false))
        assertNull(DevMode.tapMessage(left = 4, onNow = false))
    }

    @Test
    fun `3번 남았을 때부터 몇 번 더 눌러야 하는지 알린다`() {
        assertEquals("3번 더 누르면 개발자 모드 켜기", DevMode.tapMessage(left = 3, onNow = false))
        assertEquals("1번 더 누르면 개발자 모드 끄기", DevMode.tapMessage(left = 1, onNow = true))
    }

    @Test
    fun `다 누르면 켜졌는지 꺼졌는지 알린다`() {
        assertEquals("🛠 개발자 모드를 켰어요", DevMode.tapMessage(left = 0, onNow = true))
        assertEquals("개발자 모드를 껐어요", DevMode.tapMessage(left = 0, onNow = false))
    }
}
