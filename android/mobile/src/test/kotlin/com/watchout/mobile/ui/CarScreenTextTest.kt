// 🚗 로봇카 화면 글자 시험: 연결 상자 한 줄 정리 (#254).
package com.watchout.mobile.ui

import com.watchout.gesture.CarInfo
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarLinkState
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class CarScreenTextTest {
    private val car = CarInfo(id = "demo-car", name = "데모 로봇카", host = "192.168.0.68", port = 1883)

    private fun link(state: LinkState, message: String) = CarLinkState(state = state, car = car, message = message)

    @Test
    fun `연결됨은 제목에만 쓰고 아래 줄에 다시 적지 않는다`() {
        val l = link(LinkState.CONNECTED, "연결됨")
        assertEquals("🚗 데모 로봇카 연결됨 ✓", LinkCardText.title(l))
        assertNull(LinkCardText.detail(l))
    }

    @Test
    fun `연결 중도 제목과 같은 말이면 아래 줄이 없다`() {
        assertNull(LinkCardText.detail(link(LinkState.CONNECTING, "연결 중…")))
    }

    @Test
    fun `로봇카가 알려 준 일과 끊긴 까닭은 아래 줄에 적는다`() {
        assertEquals("사용자에게 가는 중", LinkCardText.detail(link(LinkState.CONNECTED, "사용자에게 가는 중")))
        assertEquals("로봇카 응답 없음", LinkCardText.detail(link(LinkState.ERROR, "로봇카 응답 없음")))
    }

    @Test
    fun `연결 안 됨이면 아래 줄이 없다`() {
        val off = CarLinkState(message = "끊었어요")
        assertEquals("🚗 연결 안 됨", LinkCardText.title(off))
        assertNull(LinkCardText.detail(off))
    }
}
