// ChatEngine(펫 채팅 #113) 테스트: 낱말로 알아들으면 AI에 안 묻기, 오프라인 답장, 로봇카 미연결 안내,
// 서버 명령 검사(fromWire), "어떤 물건?" 대답 (#138).
package com.watchout.command

import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class PetChatTest {

    private val sent = mutableListOf<RobotCommand>()
    private var asked = 0

    private var clock = 0L

    private fun engine(answer: PetAnswer? = null, carConnected: Boolean = true, fail: Boolean = false) = ChatEngine(
        brain = PetBrain { _, _ ->
            asked++
            if (fail) error("offline")
            answer ?: PetAnswer("멍?", null)
        },
        send = { sent += it; carConnected },
        now = { clock },
    )

    @Test
    fun `정해진 말은 AI에게 묻지 않고 바로 보낸다`() = runTest {
        val lines = engine().handle("이리 와", emptyList())

        assertEquals(listOf(RobotCommand.Approach), sent)
        assertEquals(0, asked)
        assertEquals(ChatRole.USER, lines[0].role)
        assertEquals("지금 갈게요.", lines[1].text)
        assertEquals("이리 와", lines[1].commandLabel)
    }

    @Test
    fun `낱말 해석기가 모르는 자연스러운 말은 AI에게 묻는다`() = runTest {
        val e = engine(PetAnswer("폰 가져올게요 🦴", RobotCommand.Grab(GrabTarget.PHONE)))

        val lines = e.handle("핸드폰 어디 있는지 모르겠네 좀 줄래", emptyList())

        assertEquals(1, asked)
        assertEquals(listOf<RobotCommand>(RobotCommand.Grab(GrabTarget.PHONE)), sent)
        assertEquals("휴대폰 가져오기", lines[1].commandLabel)
    }

    @Test
    fun `가져다줘만 하면 물건을 묻고, 다음 말에서 물건 이름만 들어도 된다`() = runTest {
        val e = engine()
        val ask = e.handle("가져다줘", emptyList())
        assertTrue("무엇을" in ask[1].text)
        assertTrue(sent.isEmpty())

        e.handle("안경", ask)

        assertEquals(listOf<RobotCommand>(RobotCommand.Grab(GrabTarget.GLASSES)), sent)
        assertEquals(0, asked)
    }

    @Test
    fun `인터넷이 없으면 낱말로 말해 달라고 안내한다`() = runTest {
        val lines = engine(fail = true).handle("오늘 기분이 어때", emptyList())

        assertTrue("이리 와" in lines[1].text)
        assertTrue(sent.isEmpty())
    }

    @Test
    fun `인터넷이 없으면 인터넷 연결을 확인하라고 한다`() = runTest {
        val e = ChatEngine(brain = { _, _ -> throw OfflineException() }, send = { true }, now = { 0L })
        val lines = e.handle("오늘 날씨 어때", emptyList())
        assertTrue("인터넷 연결을 확인해 주세요" in lines[1].text)
    }

    @Test
    fun `로봇카로 못 보내면 답장에 알린다`() = runTest {
        val lines = engine(carConnected = false).handle("멈춰", emptyList())

        // 연결 안 됨인지 폰이 막았는지는 🚗 최근 일에 남는다 (#300)
        assertTrue(ChatEngine.NOT_SENT in lines[1].text)
    }

    @Test
    fun `서버 명령은 정해진 것만 받고 숫자 범위를 제한한다`() {
        assertEquals(RobotCommand.Grab(GrabTarget.CUP), RobotCommand.fromWire(mapOf("cmd" to "grab", "target" to "cup")))
        assertNull(RobotCommand.fromWire(mapOf("cmd" to "grab", "target" to "knife")))
        assertNull(RobotCommand.fromWire(mapOf("cmd" to "call_119")))
        // 따라와는 앱에서 뺐다(2026-12-15). 예전 서버가 보내도 이리 와로 읽는다
        assertEquals(RobotCommand.Approach, RobotCommand.fromWire(mapOf("cmd" to "follow", "target" to "user")))
        assertEquals(RobotCommand.Move(100), RobotCommand.fromWire(mapOf("cmd" to "move", "dist_cm" to 5000)))
        assertEquals(RobotCommand.Turn(-90), RobotCommand.fromWire(mapOf("cmd" to "turn", "angle_deg" to -90.0)))
        assertNull(RobotCommand.fromWire(mapOf("cmd" to "turn", "angle_deg" to "왼쪽")))
    }

    @Test
    fun `빈 말은 무시한다`() = runTest {
        assertTrue(engine().handle("   ", emptyList()).isEmpty())
    }

    @Test
    fun `물건을 물은 뒤 상관없는 말은 AI가 앞 대화를 보고 판단한다`() = runTest {
        val e = engine()
        val ask = e.handle("가져다줘", emptyList())

        e.handle("내일 약속이 몇 시였지", ask)

        assertTrue(sent.isEmpty()) // "약속"의 "약"으로 약을 가져오지 않는다
        assertEquals(1, asked)
    }

    @Test
    fun `물건을 물은 지 오래되면 물건 이름만으로는 가져오지 않는다`() = runTest {
        val e = engine()
        val ask = e.handle("가져다줘", emptyList())
        clock += VoiceConversation.ANSWER_WINDOW_MS + 1

        e.handle("안경", ask)

        assertTrue(sent.isEmpty())
        assertEquals(1, asked) // 낱말로는 명령이 아니니 AI에게 묻는다
    }

    @Test
    fun `물어와는 물건을 묻지 않고 AI 없이 바로 인형 물어오기 (#325)`() = runTest {
        val lines = engine().handle("멍멍아 물어와 줘", emptyList())

        assertEquals(listOf(RobotCommand.FetchGame), sent)
        assertEquals(0, asked)
        assertEquals("인형 물어올게요!", lines[1].text)
        assertEquals("물어와", lines[1].commandLabel)
    }

    @Test
    fun `서버 AI가 물어와(game fetch)를 주면 리모컨 가져오기로 바뀌지 않는다 (#325)`() {
        val c = RobotCommand.fromWire(mapOf("cmd" to "grab", "target" to "remote", "game" to "fetch"))
        assertEquals(RobotCommand.FetchGame, c)
        assertEquals(RobotCommand.Grab(GrabTarget.REMOTE), RobotCommand.fromWire(mapOf("cmd" to "grab", "target" to "remote")))
    }
}
