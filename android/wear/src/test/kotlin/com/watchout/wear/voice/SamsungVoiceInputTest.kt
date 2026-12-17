package com.watchout.wear.voice

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 삼성 음성 입력 결과 정리 (#325) */
class SamsungVoiceInputTest {

    @Test
    fun `앞뒤 공백을 지우고 빈 것과 같은 것을 뺀다`() {
        val out = SamsungVoiceInput.cleanCandidates(listOf("  이리 와 ", "", "   ", "이리 와", "이리와"))
        assertEquals(listOf("이리 와", "이리와"), out)
    }

    @Test
    fun `후보 순서는 그대로 둔다`() {
        assertEquals(listOf("멈춰", "멈처"), SamsungVoiceInput.cleanCandidates(listOf("멈춰", "멈처")))
    }

    @Test
    fun `빈 결과는 빈 목록`() {
        assertTrue(SamsungVoiceInput.cleanCandidates(emptyList()).isEmpty())
    }

    @Test
    fun `물어와는 채팅을 거치지 않고 물어와 명령`() {
        assertEquals(SamsungVoiceInput.Route.Fetch, SamsungVoiceInput.route(listOf(" 물어와 ")))
        assertEquals(SamsungVoiceInput.Route.Fetch, SamsungVoiceInput.route(listOf("멍멍아 물어 와!")))
        assertEquals(SamsungVoiceInput.Route.Fetch, SamsungVoiceInput.route(listOf("인형 물어다 줘")))
    }

    @Test
    fun `물어봐는 물어와가 아니라 채팅`() {
        assertEquals(SamsungVoiceInput.Route.Chat("날씨 물어봐"), SamsungVoiceInput.route(listOf("날씨 물어봐")))
    }

    @Test
    fun `그 밖의 말은 채팅으로 보낸다`() {
        assertEquals(SamsungVoiceInput.Route.Chat("재롱 부려 봐"), SamsungVoiceInput.route(listOf("재롱 부려 봐")))
    }

    @Test
    fun `멈춤 낱말이 섞여 있으면 채팅을 기다리지 않고 바로 멈춤`() {
        assertEquals(SamsungVoiceInput.Route.Stop, SamsungVoiceInput.route(listOf("이리 와 아니 멈춰")))
        assertEquals(SamsungVoiceInput.Route.Stop, SamsungVoiceInput.route(listOf("이리 와", "그만")))
    }

    @Test
    fun `아무 말도 없으면 Nothing`() {
        assertEquals(SamsungVoiceInput.Route.Nothing, SamsungVoiceInput.route(listOf("", "  ")))
    }

    @Test
    fun `채팅 글자는 200자까지만`() {
        val r = SamsungVoiceInput.route(listOf("가".repeat(300))) as SamsungVoiceInput.Route.Chat
        assertEquals(SamsungVoiceInput.MAX_CHAT_CHARS, r.text.length)
    }
}
