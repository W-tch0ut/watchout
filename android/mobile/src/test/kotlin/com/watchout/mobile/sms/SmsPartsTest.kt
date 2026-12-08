// SmsParts 시험: 긴 문자를 한 통 크기로 나누기 (#194).
package com.watchout.mobile.sms

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class SmsPartsTest {
    @Test
    fun `70자까지는 한 통이다`() {
        val text = "가".repeat(SmsParts.SINGLE)
        assertEquals(listOf(text), SmsParts.split(text))
        assertEquals(listOf(""), SmsParts.split(""))
    }

    @Test
    fun `70자를 넘으면 67자씩 나누고, 이어 붙이면 원래 글이다`() {
        val text = "가".repeat(150)
        val parts = SmsParts.split(text)
        assertEquals(listOf(67, 67, 16), parts.map { it.length })
        assertEquals(text, parts.joinToString(""))
    }

    @Test
    fun `이모지는 가운데서 자르지 않는다`() {
        // 66자 뒤에 🚨(두 칸) → 67번째 칸에서 끊으면 반쪽이 된다
        val text = "가".repeat(66) + "🚨" + "나".repeat(10)
        val parts = SmsParts.split(text)
        assertEquals(text, parts.joinToString(""))
        assertTrue(parts.all { it.length <= SmsParts.MULTI })
        parts.forEach { part ->
            assertFalse(Character.isHighSurrogate(part.last()), "반쪽 이모지로 끝남")
            assertFalse(Character.isLowSurrogate(part.first()), "반쪽 이모지로 시작")
        }
    }
}
