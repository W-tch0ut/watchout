// GuardianRelay 시험 (#216): 보호자 질문에 한 번만 답하기, 실패하면 다음에 다시, 받기 켜고 끄기.
package com.watchout.mobile.chat

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class GuardianRelayTest {

    private val repo = FakeGuardianChats()
    private val logs = mutableListOf<String>()

    private fun TestScope.relay() = GuardianRelay(
        repo = repo,
        composeReply = { patient, pet -> "$pet: ${patient}님 곁에 있어요" },
        addLog = { logs += it },
        // backgroundScope 일은 advanceUntilIdle이 끝까지 돌리지 않아서, 같은 시계의 보통 디스패처를 쓴다
        scope = CoroutineScope(SupervisorJob() + StandardTestDispatcher(testScheduler)),
        clock = { 10_000_000L },
    )

    @Test
    fun `새 질문에 지금 이름으로 한 번만 답하고 채팅에 남긴다`() = runTest {
        val relay = relay()
        var name = "홍길동"
        relay.startInbox("p1", patientName = { name }, petName = { "바둑이" })
        assertEquals(10_000_000L - GuardianRelay.FRESH_MS, repo.listenSince)

        name = "홍길순" // 받기를 켠 뒤 이름을 바꿔도 답할 때 새 이름을 쓴다
        repo.push(GuardianQuestion("q1", "김딸", answered = false))
        repo.push(GuardianQuestion("q1", "김딸", answered = false)) // 같은 질문이 또 온다 (스냅샷)
        advanceUntilIdle()

        assertEquals(listOf("q1" to "바둑이: 홍길순님 곁에 있어요"), repo.replies)
        assertEquals(listOf("보호자 김딸님이 로봇카로 상태를 확인했어요."), logs)
    }

    @Test
    fun `답하지 못하면 다음에 다시 답한다`() = runTest {
        val relay = relay()
        relay.startInbox("p1", { "홍길동" }, { "바둑이" })
        repo.failReply = true
        repo.push(GuardianQuestion("q1", "", answered = false))
        advanceUntilIdle()
        assertTrue(repo.replies.isEmpty())
        assertTrue(logs.isEmpty())

        repo.failReply = false
        repo.push(GuardianQuestion("q1", "", answered = false))
        advanceUntilIdle()
        assertEquals(1, repo.replies.size)
        assertEquals(listOf("보호자 보호자님이 로봇카로 상태를 확인했어요."), logs) // 이름이 없으면 "보호자"
    }

    @Test
    fun `이미 답한 질문과 앱이 꺼져 있을 때 깨워서 답하기`() = runTest {
        val relay = relay()
        repo.recent = listOf(GuardianQuestion("old", "김딸", answered = true), GuardianQuestion("new", "김딸", answered = false))

        relay.answerPending("p1", "홍길동", "바둑이")

        assertEquals(listOf("new"), repo.replies.map { it.first })
    }

    @Test
    fun `같은 계정이면 받기를 다시 켜지 않고, 멈추면 닫는다`() = runTest {
        val relay = relay()
        relay.startInbox("p1", { "" }, { "" })
        relay.startInbox("p1", { "" }, { "" })
        assertEquals(1, repo.listens)
        assertEquals("p1", relay.listeningTo)

        relay.stopInbox()
        assertTrue(repo.closed)
        assertNull(relay.listeningTo)
    }

    @Test
    fun `보호자가 물으면 기다리는 시간과 함께 저장소에 남긴다`() = runTest {
        val relay = relay()
        repo.answer = "괜찮아요"

        assertEquals("괜찮아요", relay.ask(RemoteTarget("p1", "g1", "김딸"), "어때?"))
        assertEquals(listOf("p1|g1|김딸|어때?|${GuardianRelay.WAIT_MS}"), repo.asked)
    }

    private class FakeGuardianChats : GuardianChatRepository {
        var listens = 0
        var listenSince = 0L
        var closed = false
        private var onQuestions: ((List<GuardianQuestion>) -> Unit)? = null
        val replies = mutableListOf<Pair<String, String>>()
        var failReply = false
        var recent: List<GuardianQuestion> = emptyList()
        var answer: String? = null
        val asked = mutableListOf<String>()

        fun push(q: GuardianQuestion) = onQuestions?.invoke(listOf(q))

        override suspend fun ask(patientUid: String, guardianUid: String, guardianName: String, text: String, waitMs: Long): String? {
            asked += "$patientUid|$guardianUid|$guardianName|$text|$waitMs"
            return answer
        }

        override fun listen(patientUid: String, sinceMs: Long, onQuestions: (List<GuardianQuestion>) -> Unit): AutoCloseable {
            listens++
            listenSince = sinceMs
            this.onQuestions = onQuestions
            return AutoCloseable { closed = true }
        }

        override suspend fun recent(patientUid: String, sinceMs: Long): List<GuardianQuestion> = recent

        override suspend fun reply(patientUid: String, questionId: String, reply: String) {
            if (failReply) error("offline")
            replies += questionId to reply
        }
    }
}
