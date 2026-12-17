package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 제스처 등록·연습 직후 "보러 오기" 쉬기 (#325) */
class GestureQuietTest {

    @Test
    fun `아무 제스처도 없었으면 보러 오기를 부른다`() {
        assertTrue(GestureQuiet().allowsCheckIn(0L))
        assertTrue(GestureQuiet().allowsCheckIn(1_000_000L))
    }

    @Test
    fun `등록 중과 끝난 뒤 25초는 부르지 않는다`() {
        val q = GestureQuiet()
        q.onRegistering(100_000L)
        assertFalse(q.allowsCheckIn(100_000L))
        assertFalse(q.allowsCheckIn(100_000L + 17_000L)) // 마지막 시연 충격 뒤 17초에 나오는 보러 오기
        assertFalse(q.allowsCheckIn(100_000L + GestureQuiet.QUIET_MS))
        assertTrue(q.allowsCheckIn(100_000L + GestureQuiet.QUIET_MS + 1))
    }

    @Test
    fun `제스처를 알아들은 뒤에도 같다`() {
        val q = GestureQuiet()
        q.onGesture(50_000L)
        assertFalse(q.allowsCheckIn(60_000L))
        assertTrue(q.allowsCheckIn(80_000L))
    }
}
