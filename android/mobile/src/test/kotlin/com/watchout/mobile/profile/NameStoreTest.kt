// [NameStore] 테스트 (#113): 이름 규칙과 보일 이름.

package com.watchout.mobile.profile

import com.watchout.mobile.auth.AppUser
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class NameStoreTest {

    @Test
    fun `이름은 앞뒤 공백을 지우고 1~20자만 받는다`() {
        assertEquals("홍길동", NameStore.clean("  홍길동 "))
        assertNull(NameStore.clean("   "))
        assertNull(NameStore.clean("가".repeat(NameStore.MAX_LENGTH + 1)))
        assertEquals("가".repeat(NameStore.MAX_LENGTH), NameStore.clean("가".repeat(NameStore.MAX_LENGTH)))
    }

    @Test
    fun `정한 이름이 구글 계정 이름 대신 보인다`() {
        val google = AppUser(uid = "u", email = "a@b.com", displayName = "Google Name")
        assertEquals("홍길동", google.copy(displayName = "홍길동").shownName)
    }
}
