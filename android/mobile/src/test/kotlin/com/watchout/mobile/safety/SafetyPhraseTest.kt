// SafetyPhrase 시험: 따라 쓸 문장과 비교 규칙 (#113).
package com.watchout.mobile.safety

import com.watchout.mobile.guardian.Guardian
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class SafetyPhraseTest {
    private val mom = Guardian("g1", "엄마", "어머니", "01011112222")
    private val momPhrase = SafetyPhrase.guardianRemoval(mom)

    @Test
    fun `따라 쓸 문장에 누구·무엇인지 들어 있다`() {
        assertEquals("보호자와의 연결을 끊습니다. (엄마, 010-1111-2222)", momPhrase)
        assertEquals("로봇카와의 연결을 끊습니다. (WatchOut 로봇카)", SafetyPhrase.carDisconnect("WatchOut 로봇카"))
        assertEquals("계정을 초기화합니다. (김은진)", SafetyPhrase.accountReset("김은진"))
    }

    @Test
    fun `똑같이 쓰면 진행된다 (띄어쓰기 개수·앞뒤 공백은 봐준다)`() {
        assertTrue(SafetyPhrase.matches("보호자와의 연결을 끊습니다. (엄마, 010-1111-2222)", momPhrase))
        assertTrue(SafetyPhrase.matches("  보호자와의  연결을 끊습니다.  (엄마, 010-1111-2222) ", momPhrase))
    }

    @Test
    fun `조금이라도 다르면 진행되지 않는다`() {
        assertFalse(SafetyPhrase.matches("", momPhrase))
        assertFalse(SafetyPhrase.matches("보호자와의 연결을 끊습니다", momPhrase))
        assertFalse(SafetyPhrase.matches("보호자와의 연결을 끊습니다. (아빠, 010-1111-2222)", momPhrase))
        assertFalse(SafetyPhrase.matches("보호자와의 연결을 끊습니다. (엄마, 010-1111-2223)", momPhrase))
    }
}
