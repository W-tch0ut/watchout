// SamsungFallWatcher 테스트: 실제 워치에서 조사한 삼성 알림 모양으로 보러 오기·취소·보내기 판단 (#45).
package com.watchout.gesture

import com.watchout.gesture.SamsungFallWatcher.Decision
import com.watchout.gesture.SamsungFallWatcher.Notice
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 실제 워치에서 조사한 삼성 알림 모양으로 만든 가짜 알림 */
class SamsungFallWatcherTest {

    private val pkg = SamsungFallWatcher.SAFETY_PKG
    private val prompt = Notice(pkg, 8383, "group_id_tips_notification", ongoing = false)
    private val sos = Notice(pkg, 8281, "group_id_fgs_notification", ongoing = true) // 계속 떠 있는 "SOS"
    private val other = Notice("com.kakao.talk", 8383, null, ongoing = false)

    @Test
    fun `넘어지셨나요 알림만 낙상으로 본다`() {
        assertTrue(SamsungFallWatcher.isPrompt(prompt))
        assertTrue(SamsungFallWatcher.isPrompt(prompt.copy(id = 9999))) // id가 바뀌어도 그룹으로 알아본다
        assertFalse(SamsungFallWatcher.isPrompt(sos))
        assertFalse(SamsungFallWatcher.isPrompt(other)) // 다른 앱의 같은 id
    }

    @Test
    fun `30초 동안 응답이 없으면 한 번만 보낸다`() {
        val w = SamsungFallWatcher()
        assertEquals(Decision.CHECK, w.onPosted(prompt, 1_000)) // 감지 즉시 로봇카가 보러 온다
        assertEquals(Decision.NONE, w.onPosted(prompt, 2_000)) // 같은 알림이 갱신돼도 한 번만
        assertEquals(Decision.NONE, w.onPosted(sos, 11_000)) // SOS 준비 알림은 판단에 쓰지 않는다
        assertEquals(Decision.NONE, w.tick(30_999))

        assertEquals(Decision.SEND, w.tick(31_000))
        assertEquals(Decision.NONE, w.tick(40_000))
        // 그 뒤 삼성이 알림을 지워도 취소가 아니다 (이미 SOS로 넘어갔다)
        assertEquals(Decision.NONE, w.onRemoved(prompt, 66_000, byClick = false))
    }

    @Test
    fun `30초 안에 괜찮아요를 누르면 취소하고 보내지 않는다`() {
        val w = SamsungFallWatcher()
        w.onPosted(prompt, 1_000)

        assertEquals(Decision.CANCELLED, w.onRemoved(prompt, 8_000, byClick = false))
        assertEquals(Decision.NONE, w.tick(60_000))
    }

    @Test
    fun `알림을 눌러서 열기만 한 것은 취소가 아니다`() {
        val w = SamsungFallWatcher()
        w.onPosted(prompt, 0)

        assertEquals(Decision.NONE, w.onRemoved(prompt, 5_000, byClick = true))
        assertEquals(Decision.SEND, w.tick(30_000))
    }

    @Test
    fun `같은 알림이 다시 갱신돼도 처음 뜬 시각부터 센다`() {
        val w = SamsungFallWatcher()
        w.onPosted(prompt, 0)
        w.onPosted(prompt, 20_000)

        assertEquals(10_000L, w.msUntilDecision(20_000))
        assertEquals(Decision.SEND, w.tick(30_000))
        assertNull(w.msUntilDecision(31_000))
    }

    @Test
    fun `다른 알림이 사라지는 것은 상관없다`() {
        val w = SamsungFallWatcher()
        w.onPosted(prompt, 0)

        assertEquals(Decision.NONE, w.onRemoved(sos, 5_000, byClick = false))
        assertEquals(Decision.NONE, w.onRemoved(other, 5_000, byClick = false))
        assertEquals(Decision.SEND, w.tick(30_000))
    }
}
