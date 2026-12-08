// PushRegistrar 시험: 토큰 등록·갱신·삭제 (#77).
package com.watchout.mobile.push

import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class PushRegistrarTest {

    /** 저장·삭제를 기록하는 가짜 저장소 */
    private class FakeTokens : PushTokenRepository {
        val saved = mutableListOf<Pair<String, String>>()
        val removed = mutableListOf<Pair<String, String>>()
        var fail = false

        override suspend fun save(uid: String, token: String) {
            if (fail) error("network")
            saved += uid to token
        }

        override suspend fun remove(uid: String, token: String) {
            if (fail) error("network")
            removed += uid to token
        }
    }

    private val tokens = FakeTokens()
    private var token: String? = "t1"
    private val registrar = PushRegistrar(tokens) { token }

    @Test
    fun `로그인하면 토큰을 내 계정에 저장한다`() = runBlocking {
        assertTrue(registrar.register("u1"))
        assertEquals(listOf("u1" to "t1"), tokens.saved)
    }

    @Test
    fun `같은 토큰은 다시 저장하지 않는다`() = runBlocking {
        registrar.register("u1")
        registrar.register("u1")
        assertEquals(1, tokens.saved.size)
    }

    @Test
    fun `토큰을 못 받으면 아무것도 안 한다 (google-services 없는 빌드)`() = runBlocking {
        token = null
        assertFalse(registrar.register("u1"))
        assertTrue(tokens.saved.isEmpty())
    }

    @Test
    fun `토큰 가져오기가 실패해도 앱이 멈추지 않는다`() = runBlocking {
        val broken = PushRegistrar(tokens) { error("Firebase not initialized") }
        assertFalse(broken.register("u1"))
    }

    @Test
    fun `저장이 실패하면 false, 다음에 다시 시도한다`() = runBlocking {
        tokens.fail = true
        assertFalse(registrar.register("u1"))
        tokens.fail = false
        assertTrue(registrar.register("u1"))
        assertEquals(listOf("u1" to "t1"), tokens.saved)
    }

    @Test
    fun `새 토큰이 오면 로그인한 계정에 저장한다`() = runBlocking {
        assertTrue(registrar.onNewToken("u1", "t2"))
        assertEquals(listOf("u1" to "t2"), tokens.saved)
    }

    @Test
    fun `로그인 전에 새 토큰이 오면 저장하지 않는다`() = runBlocking {
        assertFalse(registrar.onNewToken(null, "t2"))
        assertTrue(tokens.saved.isEmpty())
    }

    @Test
    fun `로그아웃하면 저장했던 토큰을 지운다`() = runBlocking {
        registrar.register("u1")
        assertTrue(registrar.unregister("u1"))
        assertEquals(listOf("u1" to "t1"), tokens.removed)
    }

    @Test
    fun `로그아웃 뒤 다시 로그인하면 또 저장한다`() = runBlocking {
        registrar.register("u1")
        registrar.unregister("u1")
        registrar.register("u1")
        assertEquals(2, tokens.saved.size)
    }

    @Test
    fun `다른 계정으로 로그인하면 그 계정에 저장한다`() = runBlocking {
        registrar.register("u1")
        registrar.unregister("u1")
        registrar.register("u2")
        assertEquals(listOf("u1" to "t1", "u2" to "t1"), tokens.saved)
    }
}
