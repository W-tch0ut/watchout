// ChatRoom 시험 (#216): 가짜 서버·AI·받아쓰기·로봇카로 펫 채팅 두뇌를 PC에서 돌려 본다.
package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.PetAnswer
import com.watchout.command.PetBrain
import com.watchout.command.RobotCommand
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File

class ChatRoomTest {

    @TempDir
    lateinit var dir: File

    private val cloud = FakeChatCloud()
    private val carCommands = mutableListOf<RobotCommand>()
    private var carConnected = true
    private val watchCopies = mutableListOf<List<ChatMessage>>()
    private val logs = mutableListOf<String>()
    private val voiceTexts = mutableListOf<String>()
    private var online = true
    private var watchCopy: List<ChatMessage> = emptyList()

    /** 서버 AI: 기본은 바로 답한다. [brainReply]를 넣으면 그것을 기다린다 */
    private var brainReply: CompletableDeferred<PetAnswer>? = null
    private val brain = PetBrain { _, _ -> brainReply?.await() ?: PetAnswer("AI 답", null) }
    private var transcribed: String? = "이리 와"
    private var patientAnswer: String? = "괜찮아요"

    private fun TestScope.room() = ChatRoom(
        cloud = cloud,
        localStore = { uid -> ChatStore(File(dir, ChatStore.fileName(uid))) },
        watchCopy = { watchCopy },
        brain = brain,
        transcriber = { transcribed },
        sendToCar = { carCommands += it; carConnected },
        publishToWatch = { watchCopies += it },
        sendVoiceText = { voiceTexts += it },
        askPatient = { _, _ -> patientAnswer },
        isOnline = { online },
        log = { logs += it },
        // backgroundScope 일은 advanceUntilIdle이 끝까지 돌리지 않아서, 같은 시계의 보통 디스패처를 쓴다
        scope = CoroutineScope(SupervisorJob() + StandardTestDispatcher(testScheduler)),
        io = StandardTestDispatcher(testScheduler),
        clock = { 1_000L },
    )

    private fun ChatRoom.texts() = messages.value.map { it.text }

    // ── 말하기 ──

    @Test
    fun `알아들은 말은 로봇카로 보내고 대화를 폰·서버·워치에 남긴다`() = runTest {
        val room = room()
        room.useAccount("u1")
        room.say("이리 와")
        advanceUntilIdle()

        assertEquals(listOf<RobotCommand>(RobotCommand.Approach), carCommands)
        val lines = room.messages.value.takeLast(2)
        assertEquals(ChatRole.USER, lines[0].role)
        assertEquals(ChatRole.PET, lines[1].role)
        assertEquals(lines, ChatStore(File(dir, ChatStore.fileName("u1"))).load().takeLast(2))
        assertEquals(lines, cloud.appended.getValue("u1"))
        assertEquals(room.messages.value.takeLast(ChatRoom.TO_WATCH), watchCopies.last())
        assertEquals(listOf("💬 채팅 → 이리 와"), logs)
    }

    @Test
    fun `멈춤은 앞의 말이 서버 AI를 기다려도 바로 보낸다`() = runTest {
        val room = room()
        room.useAccount("u1")
        advanceUntilIdle()
        brainReply = CompletableDeferred()
        room.say("오늘 날씨 어때") // 서버 AI를 기다리며 줄을 잡는다
        runCurrent()
        assertTrue(room.thinking.value)

        room.say("멈춰")

        assertEquals(listOf<RobotCommand>(RobotCommand.Stop), carCommands) // 줄을 기다리지 않았다
        brainReply!!.complete(PetAnswer("맑아요", null))
        advanceUntilIdle()
        assertFalse(room.thinking.value)
    }

    @Test
    fun `대화를 지우면 늦게 온 AI 답을 다시 넣지 않는다`() = runTest {
        val room = room()
        room.useAccount("u1")
        advanceUntilIdle()
        brainReply = CompletableDeferred()
        room.say("오늘 날씨 어때")
        runCurrent()

        room.clear()
        runCurrent()
        brainReply!!.complete(PetAnswer("맑아요", null))
        advanceUntilIdle()

        assertEquals(1, room.messages.value.size) // 인사말만
        assertFalse(room.texts().contains("맑아요"))
        assertEquals(listOf("u1"), cloud.cleared)
    }

    @Test
    fun `AI가 답하는 동안 계정이 바뀌면 답은 말을 시작한 계정에만 저장한다`() = runTest {
        val room = room()
        room.useAccount("u1")
        advanceUntilIdle()
        brainReply = CompletableDeferred()
        room.say("오늘 날씨 어때")
        runCurrent()

        room.useAccount("u2")
        runCurrent()
        brainReply!!.complete(PetAnswer("맑아요", null))
        advanceUntilIdle()

        assertFalse(room.texts().contains("맑아요")) // u2 화면에는 없다
        val u1 = ChatStore(File(dir, ChatStore.fileName("u1"))).load()
        assertEquals("맑아요", u1.last().text)
        assertTrue(cloud.appended["u2"].isNullOrEmpty())
    }

    // ── 계정 열기 ──

    @Test
    fun `폰에 저장된 대화가 있으면 그것을 열고 없으면 서버에서 되살린다`() = runTest {
        val saved = listOf(ChatMessage(ChatRole.USER, "예전 말", 1L))
        ChatStore(File(dir, ChatStore.fileName("u1"))).save(saved)
        cloud.stored["u2"] = listOf(ChatMessage(ChatRole.PET, "서버 말", 2L), ChatMessage(ChatRole.USER, "또", 3L))
        watchCopy = listOf(ChatMessage(ChatRole.USER, "워치 사본", 4L))
        val room = room()

        room.useAccount("u1")
        advanceUntilIdle()
        assertEquals(saved, room.messages.value)

        room.useAccount("u2")
        advanceUntilIdle()
        assertEquals(listOf("서버 말", "또"), room.texts()) // 로그인한 계정에는 워치 사본을 쓰지 않는다
    }

    @Test
    fun `로그인하지 않았으면 워치에 보내 뒀던 대화에서 되살린다`() = runTest {
        watchCopy = listOf(ChatMessage(ChatRole.USER, "워치 사본", 4L))
        val room = room()

        room.useAccount(null)
        advanceUntilIdle()

        assertEquals(listOf("워치 사본"), room.texts())
    }

    @Test
    fun `서버 기록을 지우지 못했으면 기억했다가 다음에 그 계정을 열 때 다시 지우고 되살리지 않는다`() = runTest {
        cloud.stored["u1"] = listOf(ChatMessage(ChatRole.USER, "지울 말", 1L))
        cloud.failClear = true
        val room = room()
        room.useAccount("u1")
        advanceUntilIdle()

        room.clear()
        advanceUntilIdle()
        assertTrue(cloud.stored.containsKey("u1")) // 못 지웠다

        cloud.failClear = false
        room.useAccount("u2")
        advanceUntilIdle()
        room.useAccount("u1")
        advanceUntilIdle()

        assertFalse(cloud.stored.containsKey("u1")) // 다시 지웠다
        assertEquals(1, room.messages.value.size) // 지운 기록을 되살리지 않았다
    }

    // ── 음성 · 보호자 모드 ──

    @Test
    fun `녹음을 받아쓴 글자로 말하고, 인터넷이 없으면 그렇게 답한다`() = runTest {
        val room = room()
        room.useAccount("u1")
        room.hear(ByteArray(10))
        advanceUntilIdle()
        assertEquals(listOf<RobotCommand>(RobotCommand.Approach), carCommands)

        online = false
        room.hear(ByteArray(10))
        advanceUntilIdle()
        assertEquals(Net.OFFLINE, room.texts().last())
    }

    @Test
    fun `워치가 받아쓰기만 부탁하면 글자만 돌려준다`() = runTest {
        val room = room()
        transcribed = null
        room.transcribeForWatch(ByteArray(10))
        advanceUntilIdle()

        assertEquals(listOf(""), voiceTexts)
        assertTrue(carCommands.isEmpty())
    }

    @Test
    fun `보호자 모드면 로봇카를 움직이지 않고 가족 폰에 묻는다`() = runTest {
        val room = room()
        room.useAccount("g1")
        room.remote = RemoteTarget("p1", "g1", "김딸")
        room.say("이리 와")
        advanceUntilIdle()
        assertTrue(carCommands.isEmpty())
        assertEquals(listOf("이리 와", "괜찮아요"), room.texts().takeLast(2))

        patientAnswer = null
        room.say("어디야")
        advanceUntilIdle()
        assertEquals(ChatRoom.NO_PATIENT_ANSWER, room.texts().last())
    }

    @Test
    fun `내보내기 글에 누가 말했는지와 로봇카 명령이 들어간다`() = runTest {
        val room = room()
        room.useAccount("u1")
        room.say("이리 와", fromWatch = true)
        advanceUntilIdle()

        val text = room.exportText("바둑이")
        assertTrue(text.contains("[나·워치] 이리 와"))
        assertTrue(text.contains("[바둑이]"))
        assertTrue(text.contains("(로봇카: 이리 와)"))
    }

    /** 메모리 속 서버 채팅 기록 */
    private class FakeChatCloud : ChatCloudStore {
        val appended = mutableMapOf<String, MutableList<ChatMessage>>()
        val stored = mutableMapOf<String, List<ChatMessage>>()
        val cleared = mutableListOf<String>()
        var failClear = false

        override fun append(uid: String, m: ChatMessage, onFailed: (Exception) -> Unit) {
            appended.getOrPut(uid) { mutableListOf() } += m
        }

        override suspend fun loadRecent(uid: String): List<ChatMessage> = stored[uid].orEmpty()

        override suspend fun clear(uid: String) {
            if (failClear) error("offline")
            cleared += uid
            stored.remove(uid)
        }
    }
}
