// CarButtons 테스트: 모든 CarCommand에 버튼이 하나씩, 멈춰는 따로, 버튼 글자 규칙 (#137).
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CarButtonsTest {

    @Test
    fun `모든 명령에 버튼이 꼭 하나씩 있다 (새 명령을 만들면 버튼도 만들어야 한다)`() {
        val commands = CarButtons.ALL.map { it.command }
        assertEquals(CarCommand.entries.toSet(), commands.toSet(), "버튼이 없는 명령이 있다")
        assertEquals(commands.size, commands.toSet().size, "같은 명령의 버튼이 두 개 있다")
    }

    @Test
    fun `멈춰는 묶음 안에 숨지 않고 늘 따로 있다`() {
        assertFalse(CarButtons.GROUPS.flatMap { it.buttons }.any { it.command == CarCommand.STOP })
        assertEquals(CarCommand.STOP, CarButtons.STOP.command)
        assertTrue(CarButtons.STOP in CarButtons.WATCH_QUICK)
    }

    @Test
    fun `버튼 글자는 그림과 짧은 이름이다`() {
        assertEquals("⬆ 앞으로", CarButtons.of(CarCommand.FORWARD).title)
        assertTrue(CarButtons.ALL.all { it.text.length <= 6 }, "폰 한 줄 3칸에 들어가게 짧게")
    }

    @Test
    fun `새로 더한 명령도 정해진 메시지 형식으로 나간다`() {
        assertEquals(
            """{"cmd":"strafe","dist_cm":10,"source":"button","gesture":null,"ts":1}""",
            CarProtocol.command(CarCommand.STRAFE_LEFT, CarButtons.SOURCE, null, 1),
        )
        assertEquals(
            """{"cmd":"grab","target":"medicine","source":"button","gesture":null,"ts":1}""",
            CarProtocol.command(CarCommand.GRAB_MEDICINE, CarButtons.SOURCE, null, 1),
        )
    }

    @Test
    fun `물어와는 바로 grab remote를 보낸다 - 차 쪽 물어와 도구의 신호 (2026-12-15)`() {
        assertEquals("🐶 물어와", CarButtons.FETCH_GAME.title)
        assertEquals(
            """{"cmd":"grab","target":"remote","source":"button","gesture":null,"ts":1}""",
            CarProtocol.command(CarButtons.FETCH_GAME.command, CarButtons.SOURCE, null, 1),
        )
        // 리모컨 가져오기 버튼은 그대로 (of는 원래 버튼을 찾는다)
        assertEquals("📺 리모컨", CarButtons.of(CarCommand.GRAB_REMOTE).title)
    }

    @Test
    fun `워치에도 모든 버튼과 물어와가 있다 (2026-12-15)`() {
        val watch = listOf(CarButtons.CALL, CarButtons.STOP) + CarButtons.WATCH_GROUPS.flatMap { it.buttons }
        assertTrue(watch.containsAll(CarButtons.ALL))
        assertTrue(CarButtons.FETCH_GAME in watch)
        assertEquals(watch.size, watch.toSet().size) // 같은 버튼 두 번 없음
    }

    @Test
    fun `물어와 명령은 grab remote에 game 꼬리표를 단다`() {
        val json = CarProtocol.fetchGame(CarButtons.SOURCE, 1)
        assertEquals("""{"cmd":"grab","target":"remote","source":"button","gesture":null,"ts":1,"game":"fetch"}""", json)
        assertTrue(CarProtocol.isFetchGame(json))
        assertFalse(CarProtocol.isFetchGame(CarProtocol.command(CarCommand.GRAB_REMOTE, CarButtons.SOURCE, null, 1)))
        assertFalse(CarProtocol.isFetchGame("깨진 글"))
    }

    @Test
    fun `옆걸음은 차가 받는 15cm 안이다`() {
        listOf(CarCommand.STRAFE_LEFT, CarCommand.STRAFE_RIGHT).forEach {
            val cm = it.args["dist_cm"] as Int
            assertTrue(cm != 0 && kotlin.math.abs(cm) <= 15)
        }
    }

    @Test
    fun `가져오기 물건 이름은 명령 형식의 물건 목록 안이다`() {
        val allowed = setOf("phone", "medicine", "remote", "glasses", "cup")
        val targets = CarCommand.entries.filter { it.wireCmd == "grab" }.map { it.args["target"] }
        assertEquals(allowed, targets.toSet())
    }

    @Test
    fun `폰 다른 명령에는 움직이기가 없다 - 조이스틱이 맡는다 (#205)`() {
        assertFalse(CarButtons.MOVE in CarButtons.PHONE_GROUPS)
        assertTrue(CarButtons.MOVE in CarButtons.GROUPS) // 목록에는 남아 있다 (명령마다 버튼 규칙)
        assertEquals(CarButtons.GROUPS.size - 1, CarButtons.PHONE_GROUPS.size)
    }

    @Test
    fun `가져오기 묶음에는 물건 가져오기 명령이 모두 있다 - 폰은 버튼 하나로 묶는다`() {
        val grabs = CarCommand.entries.filter { it.wireCmd == "grab" }.toSet()
        assertEquals(grabs, CarButtons.FETCH.buttons.map { it.command }.toSet())
        assertTrue(CarButtons.FETCH in CarButtons.PHONE_GROUPS)
    }

    @Test
    fun `따라오기 버튼은 없다 - 이리 와는 큰 버튼 하나뿐 (2026-12-15)`() {
        assertTrue(CarButtons.ALL.none { it.command.wireCmd == "follow" })
        assertEquals(1, CarButtons.ALL.count { it.text == "이리 와" })
        assertEquals(listOf(CarButtons.CALL, CarButtons.STOP, CarButtons.of(CarCommand.SHOW_DANCE)), CarButtons.WATCH_QUICK)
        assertEquals(listOf(CarCommand.GO_HOME), CarButtons.TOGETHER.buttons.map { it.command })
    }

    @Test
    fun `재롱잔치 버튼은 폰 다른 명령과 워치에 있다 (#252)`() {
        assertEquals(
            """{"cmd":"show","name":"dance","source":"button","gesture":null,"ts":1}""",
            CarProtocol.command(CarCommand.SHOW_DANCE, CarButtons.SOURCE, null, 1),
        )
        val phone = CarButtons.PHONE_GROUPS.flatMap { it.buttons }.map { it.command }
        assertTrue(CarCommand.SHOW_DANCE in phone && CarCommand.SHOW_DANCE2 in phone)
        assertTrue(CarButtons.of(CarCommand.SHOW_DANCE) in CarButtons.WATCH_QUICK)
        assertEquals(CarCommand.SHOW_DANCE2, CarCommand.fromId("show_dance2")) // 내 제스처 저장 이름
    }
}
