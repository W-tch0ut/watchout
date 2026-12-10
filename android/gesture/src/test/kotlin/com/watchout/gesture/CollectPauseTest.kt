// CollectPause 테스트 (#236): 데이터 모으는 동안 실제 앱 감지를 쉬는 시간. 지난 값 무시, 3시간 자르기, 저절로 끝남.
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CollectPauseTest {

    private val now = 1_796_000_000_000L
    private val hour = 60 * 60 * 1000L

    @Test
    fun `처음에는 쉬지 않는다`() {
        assertFalse(CollectPause.NONE.isPaused(now))
        assertEquals(0L, CollectPause.NONE.remainingMs(now))
    }

    @Test
    fun `받은 시각까지 쉬고 그 뒤에는 저절로 다시 감지한다`() {
        val p = CollectPause.NONE.pause(now, now + hour)
        assertTrue(p.isPaused(now))
        assertTrue(p.isPaused(now + hour - 1))
        assertFalse(p.isPaused(now + hour))
        assertEquals(hour, p.remainingMs(now))
    }

    @Test
    fun `3시간보다 먼 값은 지금 + 3시간으로 자른다`() {
        val p = CollectPause.NONE.pause(now, now + 100 * hour)
        assertEquals(now + CollectPause.MAX_PAUSE_MS, p.untilMs)
        assertEquals(now + CollectPause.MAX_PAUSE_MS, CollectPause.NONE.pause(now, Long.MAX_VALUE).untilMs)
    }

    @Test
    fun `이미 지난 값은 무시하고 지금 상태를 그대로 둔다`() {
        assertEquals(CollectPause.NONE, CollectPause.NONE.pause(now, now - 1))
        assertEquals(CollectPause.NONE, CollectPause.NONE.pause(now, now))
        val p = CollectPause.NONE.pause(now, now + hour)
        assertEquals(p, p.pause(now, 0L))
    }

    @Test
    fun `다시 켜기는 바로 감지로 돌아간다`() {
        val p = CollectPause.NONE.pause(now, now + hour).resume()
        assertFalse(p.isPaused(now))
    }

    @Test
    fun `저장한 값을 읽을 때 지났으면 쉬지 않고 시계가 뒤로 갔으면 3시간으로 자른다`() {
        assertEquals(CollectPause.NONE, CollectPause.restore(now, 0L))
        assertEquals(CollectPause.NONE, CollectPause.restore(now, now - hour))
        assertEquals(now + hour, CollectPause.restore(now, now + hour).untilMs)
        // 시계가 하루 뒤로 감 → 저장한 값이 27시간 뒤로 보인다
        assertEquals(now + CollectPause.MAX_PAUSE_MS, CollectPause.restore(now, now + 27 * hour).untilMs)
    }
}
