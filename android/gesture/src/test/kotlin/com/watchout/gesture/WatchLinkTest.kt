// WatchLink·CarScanner 테스트: 폰 ↔ 워치 메시지 만들기·읽기, 빛 신호 알림(#125), 펫 채팅 한 줄 모양(#215), 로봇카 UDP 찾기.
package com.watchout.gesture

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.ServerSocket

class WatchLinkTest {

    @Test
    fun `로봇카 상태를 만들고 읽는다`() {
        val text = WatchLink.status(LinkState.CONNECTED, "데모 로봇카(PC)", "다가갑니다", ts = 5)

        assertEquals(WatchStatus(LinkState.CONNECTED, "데모 로봇카(PC)", "다가갑니다"), WatchLink.parseStatus(text))
        assertEquals(WatchStatus(LinkState.OFF, null, ""), WatchLink.parseStatus(WatchLink.status(LinkState.OFF, null, "", 1)))
        assertNull(WatchLink.parseStatus("""{"state":"flying"}"""))
        assertNull(WatchLink.parseStatus("not json"))
    }

    @Test
    fun `폰이 이리 와를 로봇카에 보냈으면 워치에 빛 켜기를 알린다 (#125)`() {
        val button = CarProtocol.command(CarCommand.APPROACH, "button", null, ts = 1)
        val chat = """{"cmd":"approach","target":"user","source":"chat","ts":2}"""

        assertEquals("""{"cmd":"approach"}""", WatchLink.beaconNotice(button, sentToCar = true))
        assertEquals("""{"cmd":"approach"}""", WatchLink.beaconNotice(chat, sentToCar = true))
        // 워치는 받은 명령 이름을 워치에서 보낼 때와 같은 규칙으로 쓴다 → 켠다
        assertTrue(BeaconBlinker.startsFor(WatchLink.parseBeaconNotice(WatchLink.beaconNotice(button, true)!!)))
    }

    @Test
    fun `로봇카가 주인 앞인지를 워치 상태에 싣고 읽는다 (#297)`() {
        val text = WatchLink.status(LinkState.CONNECTED, "로봇카", "주인 앞에 왔어요", ts = 5, carState = "arrived", carAtOwner = true)
        assertTrue(text.contains(""""at_owner":true"""))
        assertEquals(
            WatchStatus(LinkState.CONNECTED, "로봇카", "주인 앞에 왔어요", "arrived", carAtOwner = true),
            WatchLink.parseStatus(text),
        )
        // 주인 앞이 아니면 넣지 않는다 (옛 워치·옛 폰과 같은 모양). 없으면 false로 읽는다
        val notAtOwner = WatchLink.status(LinkState.CONNECTED, "로봇카", "대기 중", ts = 6)
        assertFalse(notAtOwner.contains("at_owner"))
        assertFalse(WatchLink.parseStatus(notAtOwner)!!.carAtOwner)
    }

    @Test
    fun `주인 앞이면 폰이 보낸 가져와·물어와는 워치에 빛 켜기를 알리지 않는다 (#297)`() {
        val grab = CarProtocol.command(CarCommand.GRAB_PHONE, "button", null, ts = 1)
        val fetchGame = CarProtocol.fetchGame("button", ts = 2)
        val approach = CarProtocol.command(CarCommand.APPROACH, "button", null, ts = 3)

        assertNull(WatchLink.beaconNotice(grab, sentToCar = true, carAtOwner = true))
        assertNull(WatchLink.beaconNotice(fetchGame, sentToCar = true, carAtOwner = true))
        assertEquals("""{"cmd":"grab"}""", WatchLink.beaconNotice(grab, sentToCar = true, carAtOwner = false))
        // 이리 와는 주인 앞이어도 알린다
        assertEquals("""{"cmd":"approach"}""", WatchLink.beaconNotice(approach, sentToCar = true, carAtOwner = true))
    }

    @Test
    fun `이리 와를 로봇카에 못 보냈으면 워치를 깜빡이지 않는다 (#125)`() {
        val button = CarProtocol.command(CarCommand.APPROACH, "button", null, ts = 1)

        assertNull(WatchLink.beaconNotice(button, sentToCar = false))
    }

    @Test
    fun `멈춰 등 다른 명령은 못 보냈어도 워치 빛을 끄라고 알린다 (#125)`() {
        val stop = CarProtocol.command(CarCommand.STOP, "button", null, ts = 1)
        val turn = """{"cmd":"turn","angle_deg":90,"source":"chat","ts":3}"""

        for (sent in listOf(true, false)) {
            val notice = WatchLink.beaconNotice(stop, sent)
            assertEquals("""{"cmd":"stop"}""", notice)
            assertTrue(BeaconBlinker.stopsFor(WatchLink.parseBeaconNotice(notice!!)))
        }
        assertEquals("""{"cmd":"turn"}""", WatchLink.beaconNotice(turn, sentToCar = true))
    }

    @Test
    fun `명령 형식이 아니면 알리지 않고, 틀린 알림은 무시한다 (#125)`() {
        assertNull(WatchLink.beaconNotice("not json", sentToCar = true))
        assertNull(WatchLink.beaconNotice("""{"event":"fall_suspected"}""", sentToCar = true))
        assertNull(WatchLink.parseBeaconNotice("broken"))
        assertNull(WatchLink.parseBeaconNotice("""{"state":"moving"}"""))
    }

    @Test
    fun `로봇카가 하는 일 상태(car_state)도 함께 보낸다 (#105)`() {
        val text = WatchLink.status(LinkState.CONNECTED, "WatchOut 로봇카", "사용자 앞에 왔어요", ts = 7, carState = "idle")

        assertEquals(
            """{"state":"connected","car":"WatchOut 로봇카","msg":"사용자 앞에 왔어요","car_state":"idle","ts":7}""",
            text,
        )
        assertEquals(
            WatchStatus(LinkState.CONNECTED, "WatchOut 로봇카", "사용자 앞에 왔어요", carState = "idle"),
            WatchLink.parseStatus(text),
        )
    }

    @Test
    fun `car_state가 없으면 넣지 않고, 옛 폰 앱 메시지는 null로 읽는다`() {
        val text = WatchLink.status(LinkState.CONNECTED, "로봇카", "연결됨", ts = 1)

        assertEquals("""{"state":"connected","car":"로봇카","msg":"연결됨","ts":1}""", text)
        assertNull(WatchLink.parseStatus(text)?.carState)
    }

    @Test
    fun `제스처 목록을 줄로 주고받는다`() {
        val list = listOf(
            GestureSummary("g1", "부르기 (이리 와 손짓)", CarCommand.APPROACH, 5),
            GestureSummary("g2", "탭\t들어간\n이름", CarCommand.STOP, 3),
        )

        val parsed = WatchLink.parseGestureList(WatchLink.gestureList(list))

        assertEquals(list[0], parsed[0])
        assertEquals("탭 들어간 이름", parsed[1].name) // 구분 글자는 공백으로 바꾼다
        assertEquals(emptyList<GestureSummary>(), WatchLink.parseGestureList(""))
        assertEquals(emptyList<GestureSummary>(), WatchLink.parseGestureList("g\t이름\tfly\t1")) // 모르는 명령은 버림
    }

    @Test
    fun `등록 조작을 만들고 읽는다`() {
        assertEquals(
            RegRequest(RegAction.START, name = "부르기", command = CarCommand.APPROACH),
            WatchLink.parseRegRequest(WatchLink.regStart("부르기", CarCommand.APPROACH)),
        )
        assertEquals(RegRequest(RegAction.RECORD), WatchLink.parseRegRequest(WatchLink.regAction(RegAction.RECORD)))
        assertEquals(RegRequest(RegAction.SAVE), WatchLink.parseRegRequest(WatchLink.regAction(RegAction.SAVE)))
        assertEquals(RegRequest(RegAction.DELETE, id = "g1"), WatchLink.parseRegRequest(WatchLink.regDelete("g1")))
        assertThrows<IllegalArgumentException> { WatchLink.regAction(RegAction.START) }
    }

    @Test
    fun `형식이 틀린 등록 조작은 무시한다`() {
        assertNull(WatchLink.parseRegRequest("""{"action":"start","name":"x"}""")) // 명령 없음
        assertNull(WatchLink.parseRegRequest("""{"action":"delete"}""")) // id 없음
        assertNull(WatchLink.parseRegRequest("""{"action":"dance"}"""))
        assertNull(WatchLink.parseRegRequest("[]"))
    }

    @Test
    fun `등록 진행 상황을 주고받고 저장 가능 여부를 안다`() {
        val s = RegState(RegPhase.ADDED, "부르기", count = 3, message = "3번째 ✓", note = "예상 인식 3/3\n⚠ 비슷한 제스처: 재롱 1")

        assertEquals(s, WatchLink.parseRegState(WatchLink.regState(s)))
        assertTrue(s.canSave)
        assertFalse(s.copy(count = 2).canSave) // 3번은 해야 저장
        assertFalse(s.copy(phase = RegPhase.SAVED).canSave)
        assertTrue(RegState(RegPhase.COUNTDOWN, secondsLeft = 2).busy)
        assertNull(WatchLink.parseRegState("""{"phase":"sleeping"}"""))
        // 옛 워치 앱은 등록 품질(note)을 안 보낸다 (#291)
        assertEquals("", WatchLink.parseRegState("""{"phase":"added","count":3}""")!!.note)
    }

    @Test
    fun `제스처 이름 후보는 모두 다른 이름이다`() {
        val names = GesturePresets.ALL.map { it.first }
        assertEquals(names.size, names.toSet().size)
    }

    @Test
    fun `모든 명령마다 제스처 이름 후보가 하나씩 있고 이름에 명령이 드러난다`() {
        // 2026-12-15 사용자: 집으로·옆걸음·약·안경·컵을 제스처로 못 만들었고 "내 제스처 1·2"는 무슨 명령인지 몰랐다
        val commands = GesturePresets.ALL.map { it.second }
        assertEquals(CarCommand.entries.toSet(), commands.toSet())
        assertEquals(commands.size, commands.toSet().size)
        assertTrue(GesturePresets.ALL.none { it.first.startsWith("내 제스처") })
        assertEquals(GesturePresets.ALL, GesturePresets.GROUPS.flatMap { it.second })
    }

    @Test
    fun `제스처 이름 후보로 재롱 1·2를 고를 수 있다`() {
        // 2026-12-15 사용자: 폰·워치 제스처 등록에 재롱잔치가 없었음 (#252)
        val commands = GesturePresets.ALL.map { it.second }
        assertTrue(CarCommand.SHOW_DANCE in commands)
        assertTrue(CarCommand.SHOW_DANCE2 in commands)
    }

    @Test
    fun `방송을 들으면 로봇카를 한 번씩만 찾는다`() {
        val port = ServerSocket(0).use { it.localPort } // 비어 있는 포트 하나 고르기
        val packet = """{"type":"watchout_car","id":"demo-car","name":"데모","host":"10.0.0.2","port":1883}"""
            .toByteArray(Charsets.UTF_8)
        val sender = Thread {
            DatagramSocket().use { s ->
                repeat(5) {
                    Thread.sleep(100)
                    s.send(DatagramPacket(packet, packet.size, InetAddress.getLoopbackAddress(), port))
                }
            }
        }.apply { start() }

        val found = CarScanner.scan(durationMs = 1200, port = port)
        sender.join()

        assertEquals(listOf(CarInfo("demo-car", "데모", "10.0.0.2", 1883)), found)
    }

    @Test
    fun `id가 같은 데모카 두 대는 주소로 구분해 둘 다 찾는다 (#126)`() {
        val port = ServerSocket(0).use { it.localPort }
        fun packet(host: String) =
            """{"type":"watchout_car","id":"demo-car","name":"데모 로봇카(PC)","host":"$host","port":1883}"""
                .toByteArray(Charsets.UTF_8)
        val sender = Thread {
            DatagramSocket().use { s ->
                repeat(3) {
                    Thread.sleep(100)
                    for (host in listOf("192.168.0.34", "192.168.0.68")) {
                        val p = packet(host)
                        s.send(DatagramPacket(p, p.size, InetAddress.getLoopbackAddress(), port))
                    }
                }
            }
        }.apply { start() }

        val found = CarScanner.scan(durationMs = 1000, port = port)
        sender.join()

        assertEquals(listOf("192.168.0.34", "192.168.0.68"), found.map { it.host })
        assertEquals(2, found.map { it.key }.toSet().size) // 목록 화면 key가 겹치지 않는다
    }

    @Test
    fun `갤럭시 낙상 알림 흉내 요청을 주고받는다`() {
        assertEquals(true, WatchLink.parseSamsungSim(WatchLink.samsungSim(answerOk = true)))
        assertEquals(false, WatchLink.parseSamsungSim(WatchLink.samsungSim(answerOk = false)))
        assertNull(WatchLink.parseSamsungSim("""{"answer":"maybe"}"""))
        assertNull(WatchLink.parseSamsungSim("not json"))
    }

    @Test
    fun `채팅 한 줄은 한 글자 키로 주고받고 그대로 돌아온다 (#113, #215)`() {
        val lines = listOf(
            ChatMessage(ChatRole.USER, "이리 와 \"빨리\"\n줄바꿈", 1_000L, commandLabel = "이리 와", fromWatch = true),
            ChatMessage(ChatRole.PET, "지금 갈게요.", 2_000L),
        )
        val json = WatchLink.chatList(lines)
        assertTrue(json.startsWith("""[{"r":"u","t":"""), json)
        assertTrue(json.contains(""""r":"p","t":"지금 갈게요.","ts":2000,"c":null,"w":false"""), json)
        assertEquals(lines, WatchLink.parseChatList(json))
        assertEquals(emptyList<ChatMessage>(), WatchLink.parseChatList("[]"))
        assertNull(WatchLink.parseChatList("not json"))
    }

    @Test
    fun `채팅 한 줄의 빠진 값은 기본값, 글은 한도까지 자른다`() {
        val m = WatchLink.chatMessage({ k -> if (k == "t") "안녕" else null }, fallbackTs = 77L)
        assertEquals(ChatMessage(ChatRole.PET, "안녕", 77L), m)
        val fields = WatchLink.chatFields(ChatMessage(ChatRole.USER, "가나다라", 5L), maxText = 2)
        assertEquals(linkedMapOf<String, Any?>("r" to "u", "t" to "가나", "ts" to 5L, "c" to null, "w" to false), fields)
    }

    // ── 폰이 막은 워치 명령 (#300) ──

    @Test
    fun `막힌 명령 알림은 명령 이름과 까닭만 담고 되읽힌다`() {
        val cmd = """{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":1}"""
        val notice = WatchLink.cmdBlocked(cmd, "물어와 중이라 안 보냈어요")!!
        assertEquals("""{"cmd":"approach","why":"물어와 중이라 안 보냈어요"}""", notice)
        assertEquals(WatchLink.CmdBlocked("approach", "물어와 중이라 안 보냈어요"), WatchLink.parseCmdBlocked(notice))
    }

    @Test
    fun `막힌 명령 알림 형식이 틀리면 null`() {
        assertNull(WatchLink.cmdBlocked("not json", "x"))
        assertNull(WatchLink.parseCmdBlocked("not json"))
        assertNull(WatchLink.parseCmdBlocked("""{"why":"x"}"""))
        assertEquals(WatchLink.CmdBlocked("turn", ""), WatchLink.parseCmdBlocked("""{"cmd":"turn"}"""))
    }
}
