// CarLogin 시험: 입력 검사, 브로커 거절 코드, 비밀번호 가리기 (#189).
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CarLoginTest {
    @Test
    fun `아이디와 비밀번호가 둘 다 있어야 한다`() {
        assertNull(CarLogin.validate("watchout", "s3cret"))
        assertEquals("아이디를 입력해 주세요", CarLogin.validate("  ", "s3cret"))
        assertEquals("비밀번호를 입력해 주세요", CarLogin.validate("watchout", ""))
    }

    @Test
    fun `너무 긴 입력은 막는다`() {
        val long = "a".repeat(CarLogin.MAX_LENGTH + 1)
        assertNotNull(CarLogin.validate(long, "s3cret"))
        assertNotNull(CarLogin.validate("watchout", long))
        assertNull(CarLogin.validate("a".repeat(CarLogin.MAX_LENGTH), "b".repeat(CarLogin.MAX_LENGTH)))
    }

    @Test
    fun `아이디·비밀번호 거절(4)과 권한 없음(5)만 비밀번호 문제로 본다`() {
        assertTrue(CarLogin.isAuthFailure(4))
        assertTrue(CarLogin.isAuthFailure(5))
        // 0 = 성공처럼 쓰이는 값, 3 = 브로커 사용 불가, 32103 = 서버에 연결 못 함(Paho)
        listOf(0, 1, 2, 3, 32103).forEach { assertFalse(CarLogin.isAuthFailure(it), "code $it") }
    }

    @Test
    fun `글자로 바꿔도 비밀번호는 보이지 않는다`() {
        val text = CarLogin("watchout", "s3cret").toString()
        assertFalse("s3cret" in text)
        assertTrue("watchout" in text)
    }
}
