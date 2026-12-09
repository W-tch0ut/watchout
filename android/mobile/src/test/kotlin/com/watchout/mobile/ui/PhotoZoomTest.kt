// PhotoZoom 시험: 사진 크게 보기의 확대·이동 한계 (#198).
package com.watchout.mobile.ui

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class PhotoZoomTest {
    private val w = 1000f
    private val h = 800f

    @Test
    fun `원래 크기보다 작게, 5배보다 크게는 안 된다`() {
        assertEquals(Zoom(), PhotoZoom.transform(Zoom(), 0.5f, 0f, 0f, w, h))
        assertEquals(PhotoZoom.MAX, PhotoZoom.transform(Zoom(4f), 2f, 0f, 0f, w, h).scale)
    }

    @Test
    fun `원래 크기에서는 끌어도 움직이지 않는다`() {
        assertEquals(Zoom(), PhotoZoom.transform(Zoom(), 1f, 300f, -200f, w, h))
    }

    @Test
    fun `확대한 만큼만 옮길 수 있다 (사진 밖 빈 화면이 안 보이게)`() {
        // 2배: 한쪽으로 가로 500, 세로 400까지
        val z = PhotoZoom.transform(Zoom(2f), 1f, 9999f, -9999f, w, h)
        assertEquals(Zoom(2f, 500f, -400f), z)
        assertEquals(Zoom(2f, 100f, 50f), PhotoZoom.transform(Zoom(2f), 1f, 100f, 50f, w, h))
    }

    @Test
    fun `원래 크기로 줄이면 위치도 가운데로 돌아온다`() {
        assertEquals(Zoom(), PhotoZoom.transform(Zoom(2f, 300f, 100f), 0.4f, 0f, 0f, w, h))
    }

    @Test
    fun `두 번 누르면 확대, 다시 두 번 누르면 원래대로`() {
        val big = PhotoZoom.toggle(Zoom())
        assertEquals(PhotoZoom.DOUBLE_TAP, big.scale)
        assertEquals(Zoom(), PhotoZoom.toggle(big.copy(offsetX = 120f)))
    }
}
