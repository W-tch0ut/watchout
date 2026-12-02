package com.watchout.mobile.guardian

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class GuardianRemovalTest {
    private val mom = Guardian("g1", "엄마", "어머니", "01011112222")

    @Test
    fun `따라 쓸 문장에 이름과 번호가 들어 있다`() {
        assertEquals("보호자와의 연결을 끊습니다. (엄마, 010-1111-2222)", GuardianRemoval.phrase(mom))
    }

    @Test
    fun `똑같이 쓰면 지울 수 있다 (띄어쓰기 개수·앞뒤 공백은 봐준다)`() {
        assertTrue(GuardianRemoval.matches("보호자와의 연결을 끊습니다. (엄마, 010-1111-2222)", mom))
        assertTrue(GuardianRemoval.matches("  보호자와의  연결을 끊습니다.  (엄마, 010-1111-2222) ", mom))
    }

    @Test
    fun `조금이라도 다르면 지울 수 없다`() {
        assertFalse(GuardianRemoval.matches("", mom))
        assertFalse(GuardianRemoval.matches("보호자와의 연결을 끊습니다", mom))
        assertFalse(GuardianRemoval.matches("보호자와의 연결을 끊습니다. (아빠, 010-1111-2222)", mom))
        assertFalse(GuardianRemoval.matches("보호자와의 연결을 끊습니다. (엄마, 010-1111-2223)", mom))
    }
}
