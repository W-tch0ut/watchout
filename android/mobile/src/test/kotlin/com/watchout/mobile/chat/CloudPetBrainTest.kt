// CloudPetBrain 시험 (#216): 가짜 서버 함수로 petChat 답 읽기·명령 다시 검사·오프라인.
package com.watchout.mobile.chat

import com.watchout.command.ChatEngine
import com.watchout.command.OfflineException
import com.watchout.command.RobotCommand
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class CloudPetBrainTest {

    private val calls = mutableListOf<Pair<String, Map<String, Any?>>>()
    private var answer: Map<*, *>? = null
    private var online = true
    private val brain = CloudPetBrain({ name, request -> calls += name to request; answer }, { online })

    @Test
    fun `답과 명령을 읽는다`() = runTest {
        answer = mapOf("reply" to "갈게요", "command" to mapOf("cmd" to "approach", "target" to "user"))

        val a = brain.ask("이리 와 줄래", emptyList())

        assertEquals("갈게요", a.reply)
        assertEquals(RobotCommand.Approach, a.command)
        assertEquals("petChat", calls.single().first)
    }

    @Test
    fun `서버가 이상한 명령을 주면 버리고, 빈 답이면 못 알아들었다고 한다`() = runTest {
        answer = mapOf("reply" to "", "command" to mapOf("cmd" to "self_destruct"))

        val a = brain.ask("아무 말", emptyList())

        assertEquals(ChatEngine.NOT_UNDERSTOOD, a.reply)
        assertNull(a.command)
    }

    @Test
    fun `인터넷이 없으면 서버를 부르지 않는다`() = runTest {
        online = false

        assertThrows<OfflineException> { brain.ask("아무 말", emptyList()) }
        assertEquals(0, calls.size)
    }
}
