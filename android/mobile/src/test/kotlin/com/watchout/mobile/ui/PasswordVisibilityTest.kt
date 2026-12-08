// [PasswordVisibility] 테스트 (#191): 비밀번호 보기/숨기기에 따라 바뀌는 값.

package com.watchout.mobile.ui

import androidx.compose.foundation.text.input.TextObfuscationMode
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class PasswordVisibilityTest {

    @Test
    fun `숨김이면 로그인 칸은 글자를 가리고, 보기면 그대로 보여준다`() {
        assertEquals(TextObfuscationMode.RevealLastTyped, PasswordVisibility.obfuscation(visible = false))
        assertEquals(TextObfuscationMode.Visible, PasswordVisibility.obfuscation(visible = true))
    }

    @Test
    fun `숨김이면 백업 비밀번호 칸은 점으로 가리고, 보기면 그대로 보여준다`() {
        assertTrue(PasswordVisibility.transformation(visible = false) is PasswordVisualTransformation)
        assertEquals(VisualTransformation.None, PasswordVisibility.transformation(visible = true))
    }

    @Test
    fun `버튼 설명은 누르면 일어날 일을 말한다`() {
        assertEquals("비밀번호 보기", PasswordVisibility.description(visible = false))
        assertEquals("비밀번호 숨기기", PasswordVisibility.description(visible = true))
    }
}
