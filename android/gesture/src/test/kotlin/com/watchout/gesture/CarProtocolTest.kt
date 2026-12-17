// CarProtocol 테스트: 폰 ↔ 로봇카 메시지 만들기·읽기가 CLAUDE.md "명령 메시지 형식"과 글자 그대로 같은지 (#34).
package com.watchout.gesture

import com.watchout.command.GrabTarget
import com.watchout.command.RobotCommand
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows

class CarProtocolTest {

    @Test
    fun `명령 메시지는 cmd와 값, source, gesture, ts를 담는다`() {
        val json = CarProtocol.command(CarCommand.APPROACH, "gesture", "부르기", 1_795_000_000_000)

        assertEquals(
            """{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":1795000000000}""",
            json,
        )
    }

    @Test
    fun `명령 앞부분은 음성 명령(#71)과 같은 형식이다`() {
        // #71 RobotCommand.toJson()이 만드는 값과 같아야 로봇카가 제스처·음성을 똑같이 받는다
        val expected = mapOf(
            CarCommand.STOP to """{"cmd":"stop"""",
            CarCommand.APPROACH to """{"cmd":"approach","target":"user"""",
            CarCommand.GRAB_PHONE to """{"cmd":"grab","target":"phone"""",
            CarCommand.TURN_LEFT to """{"cmd":"turn","angle_deg":90""",
            CarCommand.TURN_RIGHT to """{"cmd":"turn","angle_deg":-90""",
            CarCommand.FORWARD to """{"cmd":"move","dist_cm":30""",
            CarCommand.BACKWARD to """{"cmd":"move","dist_cm":-30""",
            CarCommand.GO_HOME to """{"cmd":"go_home"""",
            CarCommand.STRAFE_LEFT to """{"cmd":"strafe","dist_cm":10""",
            CarCommand.STRAFE_RIGHT to """{"cmd":"strafe","dist_cm":-10""",
            CarCommand.GRAB_MEDICINE to """{"cmd":"grab","target":"medicine"""",
            CarCommand.GRAB_REMOTE to """{"cmd":"grab","target":"remote"""",
            CarCommand.GRAB_GLASSES to """{"cmd":"grab","target":"glasses"""",
            CarCommand.GRAB_CUP to """{"cmd":"grab","target":"cup"""",
            CarCommand.SHOW_DANCE to """{"cmd":"show","name":"dance"""",
            CarCommand.SHOW_DANCE2 to """{"cmd":"show","name":"dance2"""",
        )
        assertEquals(CarCommand.entries.toSet(), expected.keys, "이름표 명령마다 글자 그대로를 적어 둔다")
        for ((cmd, prefix) in expected) {
            val json = CarProtocol.command(cmd, CarProtocol.SOURCE_GESTURE, null, 1)
            assertEquals(true, json.startsWith("$prefix,\"source\""), "$cmd → $json")
            // 명령 표현은 RobotCommand 하나 (#215): 이름표 명령의 앞부분 = RobotCommand.toJson()
            assertEquals("$prefix}", cmd.robot.toJson())
        }
    }

    @Test
    fun `이름표 없는 말 명령도 같은 길로 보내고, 같은 값이면 이름표를 찾는다 (#215)`() {
        val json = CarProtocol.command(RobotCommand.Turn(180), CarProtocol.SOURCE_VOICE, null, 5)
        assertEquals("""{"cmd":"turn","angle_deg":180,"source":"voice","gesture":null,"ts":5}""", json)
        assertEquals(CarCommand.TURN_LEFT, CarCommand.of(RobotCommand.Turn(90)))
        assertEquals(CarCommand.GRAB_CUP, CarCommand.of(RobotCommand.Grab(GrabTarget.CUP)))
        assertNull(CarCommand.of(RobotCommand.Turn(180)))
    }

    @Test
    fun `source 글자는 CLAUDE md 표와 같다 (#215)`() {
        assertEquals(
            listOf("gesture", "button", "voice", "chat", "arm", "sensor", "check", "samsung", "test_button", "phone_test"),
            listOf(
                CarProtocol.SOURCE_GESTURE, CarProtocol.SOURCE_BUTTON, CarProtocol.SOURCE_VOICE, CarProtocol.SOURCE_CHAT,
                CarProtocol.SOURCE_ARM, CarProtocol.SOURCE_SENSOR, CarProtocol.SOURCE_CHECK, CarProtocol.SOURCE_SAMSUNG,
                CarProtocol.SOURCE_TEST_BUTTON, CarProtocol.SOURCE_PHONE_TEST,
            ),
        )
        assertEquals(CarProtocol.SOURCE_BUTTON, CarButtons.SOURCE)
        assertEquals(CarProtocol.SOURCE_SAMSUNG, SamsungFallWatcher.SOURCE)
    }

    @Test
    fun `쿵 보러 오기는 로봇카가 한가할 때만 (#45)`() {
        val check = CarProtocol.command(CarCommand.APPROACH, CarProtocol.SOURCE_CHECK, null, 1)
        assertEquals(true, CarProtocol.isCheckIn(check))
        assertEquals(false, CarProtocol.isCheckIn(CarProtocol.command(CarCommand.APPROACH, "gesture", "부르기", 1)))
        assertEquals(false, CarProtocol.isCheckIn("not json"))

        assertEquals(true, CarProtocol.isCarFree(null)) // 아직 상태를 모르면 한가하다고 본다
        assertEquals(true, CarProtocol.isCarFree("idle"))
        assertEquals(true, CarProtocol.isCarFree("arrived"))
        assertEquals(false, CarProtocol.isCarFree("moving"))
        assertEquals(false, CarProtocol.isCarFree("grabbing"))
        assertEquals(false, CarProtocol.isCarFree("checking")) // 낙상 확인 중
    }

    @Test
    fun `낙상 의심을 다시 읽으면 어디서 감지했는지도 안다 (#45)`() {
        val s = CarProtocol.parseFallSuspected(CarProtocol.fallSuspected(7, 0f, "samsung"))!!

        assertEquals(FallSuspected(7, 0f, "samsung"), s)
        assertEquals("", CarProtocol.parseFallSuspected("""{"event":"fall_suspected","ts":1}""")!!.source)
    }

    @Test
    fun `음성 명령(#71)에 source와 시각을 덧붙인다`() {
        assertEquals(
            """{"cmd":"grab","target":"phone","source":"voice","ts":7}""",
            CarProtocol.withSource("""{"cmd":"grab","target":"phone"}""", "voice", 7),
        )
        assertEquals(
            """{"cmd":"turn","angle_deg":-90,"source":"voice","ts":7}""",
            CarProtocol.withSource("""{"cmd":"turn","angle_deg":-90}""", "voice", 7),
        )
        assertEquals("not json", CarProtocol.withSource("not json", "voice", 7)) // 명령이 아니면 그대로
    }

    @Test
    fun `버튼으로 보낸 명령은 gesture가 null이다`() {
        val m = Json.parseFlat(CarProtocol.command(CarCommand.STOP, "button", null, 1))

        assertEquals("stop", m["cmd"])
        assertNull(m["gesture"])
    }

    @Test
    fun `낙상 의심 메시지`() {
        val m = Json.parseFlat(CarProtocol.fallSuspected(5, 3.25f, "test_button"))

        assertEquals("fall_suspected", m["event"])
        assertEquals(3.25, m["impact_g"])
        assertEquals("test_button", m["source"])
    }

    @Test
    fun `토픽은 차 아이디로 나뉜다`() {
        assertEquals("watchout/cars/demo-car/cmd", CarProtocol.cmdTopic("demo-car"))
        assertEquals("watchout/cars/demo-car/fall/result", CarProtocol.fallResultTopic("demo-car"))
    }

    @Test
    fun `로봇카 방송을 읽고 다른 형식은 무시한다`() {
        val car = CarProtocol.parseDiscovery(
            """{"type":"watchout_car","id":"demo-car","name":"데모 로봇카","host":"192.168.0.34","port":1883}""",
        )!!

        assertEquals(CarInfo("demo-car", "데모 로봇카", "192.168.0.34", 1883), car)
        assertEquals("tcp://192.168.0.34:1883", car.brokerUri)
        assertNull(CarProtocol.parseDiscovery("""{"type":"something_else","id":"x","host":"h"}"""))
        assertNull(CarProtocol.parseDiscovery("hello"))
    }

    @Test
    fun `상태와 낙상 확인 결과를 읽는다`() {
        assertEquals(CarStatus("moving", "가는 중"), CarProtocol.parseStatus("""{"state":"moving","msg":"가는 중"}"""))
        assertEquals(FallResult(true, "알림 보냄"), CarProtocol.parseFallResult("""{"confirmed":true,"msg":"알림 보냄"}"""))
        assertNull(CarProtocol.parseFallResult("""{"msg":"확인 결과 없음"}"""))
        // 판단하지 못함 (#257): 없으면 판단한 것, false면 confirmed가 true로 와도 확정이 아니다
        assertEquals(true, CarProtocol.parseFallResult("""{"confirmed":false,"msg":"아님"}""")!!.checked)
        val unjudged = CarProtocol.parseFallResult("""{"confirmed":true,"checked":false,"msg":"모름"}""")!!
        assertEquals(false, unjudged.checked)
        assertEquals(false, unjudged.confirmed)
        assertEquals(true, CarProtocol.parseFallResult("""{"confirmed":false,"checked":null,"msg":"x"}""")!!.checked)
    }

    @Test
    fun `쓰러짐 확정 결과는 낙상 시각, 충격, 움직임, 사진을 함께 읽는다 (#78)`() {
        val json = """{"confirmed":true,"msg":"확인","ts":1795000000000,"impact_g":3.2,"moving":false,"photo_b64":"AQID"}"""

        assertEquals(
            FallResult(true, "확인", ts = 1_795_000_000_000, impactG = 3.2f, moving = false, photoB64 = "AQID"),
            CarProtocol.parseFallResult(json),
        )
        // 워치에는 사진을 빼고 보낸다
        assertEquals("""{"confirmed":true,"msg":"확인"}""", CarProtocol.fallResultForWatch(CarProtocol.parseFallResult(json)!!))
    }

    @Test
    fun `폰이 보낸 낙상 의심을 다시 읽는다`() {
        val sent = CarProtocol.fallSuspected(1_795_000_000_000, 3.25f, "sensor")

        assertEquals(FallSuspected(1_795_000_000_000, 3.25f, "sensor"), CarProtocol.parseFallSuspected(sent))
        assertNull(CarProtocol.parseFallSuspected("""{"event":"other","ts":1}"""))
        assertNull(CarProtocol.parseFallSuspected("""{"event":"fall_suspected"}""")) // 시각이 없으면 맞춰 볼 수 없다
    }

    @Test
    fun `JSON 문자열의 특수문자를 주고받을 수 있다`() {
        val text = "따옴표\" 역슬래시\\ 줄바꿈\n탭\t"
        val json = Json.obj(mapOf("t" to text))

        assertEquals(text, Json.parseFlat(json)["t"])
        assertEquals("가", Json.parseFlat("""{"t":"가"}""")["t"])
    }

    @Test
    fun `깨진 JSON은 예외`() {
        assertThrows<IllegalArgumentException> { Json.parseFlat("""{"a":1""") }
        assertThrows<IllegalArgumentException> { Json.parseFlat("""{"a":1} x""") }
    }

    @Test
    fun `명령 아이디로 명령을 찾는다`() {
        assertEquals(CarCommand.GRAB_PHONE, CarCommand.fromId("grab_phone"))
        assertNull(CarCommand.fromId("fly"))
    }

    @Test
    fun `예전 따라와 제스처는 지우지 않고 이리 와로 읽는다 (2026-12-15 따라와 없앰)`() {
        assertEquals(CarCommand.APPROACH, CarCommand.fromId("follow"))
        assertTrue(CarCommand.entries.none { it.wireCmd == "follow" })
        assertTrue(GesturePresets.ALL.none { it.second.wireCmd == "follow" })
    }

    @Test
    fun `모르는 배열·객체 필드가 있어도 나머지는 읽는다`() {
        val status = CarProtocol.parseStatus("""{"state":"moving","box":[1,{"a":"]"}],"extra":{"k":[2]},"msg":"가는 중"}""")
        assertEquals(CarStatus("moving", "가는 중"), status)
        val m = Json.parseFlat("""{"a":[],"b":{},"c":1}""")
        assertEquals(null, m["a"])
        assertEquals(null, m["b"])
        assertEquals(1L, m["c"])
    }

    @Test
    fun `확인 편지에 간격을 적는다 (차가 끊김을 판단)`() {
        val m = Json.parseFlat(CarProtocol.ping(5L, 1_000L))
        assertEquals(5L, m["ts"])
        assertEquals(1_000L, m["every_ms"])
    }

    @Test
    fun `강제 정지는 stop에 emergency를 붙인다`() {
        val m = Json.parseFlat(CarProtocol.emergencyStop("button", 1L))
        assertEquals("stop", m["cmd"])
        assertEquals(true, m["emergency"])
        assertEquals("watchout/cars/wo-pi/arm/cmd", CarProtocol.armCmdTopic("wo-pi"))
        assertEquals("stop", Json.parseFlat(CarProtocol.ARM_STOP)["cmd"])
    }

    @Test
    fun `배터리 토픽 (OLED, Python과 같음)`() {
        assertEquals("watchout/cars/wo-pi/battery", CarProtocol.batteryTopic("wo-pi"))
    }

    @Test
    fun `소리 켜기 끄기 토픽과 메시지 (앱 🔊)`() {
        assertEquals("watchout/cars/wo-pi/speaker", CarProtocol.speakerTopic("wo-pi"))
        assertEquals("""{"on":false}""", CarProtocol.speaker(false))
        assertEquals("""{"on":true}""", CarProtocol.speaker(true))
        // 소리 크기 (#254): Python protocol.speaker(on, volume)와 같은 모양, 0~100으로 자름
        assertEquals("""{"on":true,"volume":75}""", CarProtocol.speaker(true, 75))
        assertEquals("""{"on":false,"volume":100}""", CarProtocol.speaker(false, 250))
        assertEquals("""{"on":true,"volume":0}""", CarProtocol.speaker(true, -5))
        // 앱 막대 칸: 5% 단위, 5~100 (0%는 고르지 않음, 끄기는 스위치)
        assertEquals(50, CarProtocol.speakerVolumeStep(CarProtocol.SPEAKER_VOLUME_DEFAULT))
        assertEquals(65, CarProtocol.speakerVolumeStep(63))
        assertEquals(60, CarProtocol.speakerVolumeStep(62))
        assertEquals(5, CarProtocol.speakerVolumeStep(0))
        assertEquals(100, CarProtocol.speakerVolumeStep(250))
    }

    @Test
    fun `차 살아 있음 토픽과 메시지를 읽는다 (#126)`() {
        assertEquals("watchout/cars/wo-pi/online", CarProtocol.onlineTopic("wo-pi"))
        assertEquals("watchout/cars/wo-pi/ping/phone-1", CarProtocol.pingTopic("wo-pi", "phone-1"))
        assertEquals(true, CarProtocol.parseOnline("""{"online":true}"""))
        // demo/protocol.py online()이 만드는 모양 그대로 (콜론 뒤 띄어쓰기)
        assertEquals(false, CarProtocol.parseOnline("""{"online": false}"""))
        for (bad in listOf("", "not json", """{"online":"yes"}""", """{"state":"idle"}""")) {
            assertNull(CarProtocol.parseOnline(bad), bad)
        }
    }

    @Test
    fun `주인 앞 토픽과 메시지를 읽는다 (#297)`() {
        assertEquals("watchout/cars/wo-pi/at_owner", CarProtocol.atOwnerTopic("wo-pi"))
        // demo/protocol.py at_owner()가 만드는 모양 그대로 (콜론 뒤 띄어쓰기)
        assertEquals(true, CarProtocol.parseAtOwner("""{"at_owner": true}"""))
        assertEquals(false, CarProtocol.parseAtOwner("""{"at_owner":false}"""))
        for (bad in listOf("", "not json", """{"at_owner":"yes"}""", """{"at_owner":1}""", """{"online":true}""")) {
            assertNull(CarProtocol.parseAtOwner(bad), bad)
        }
    }

    @Test
    fun `조이스틱 조종 메시지는 drive와 세 속도를 담는다 (#205, 파이썬 protocol drive와 같은 모양)`() {
        val json = CarProtocol.drive(0.2, -0.1, 0.5, "button", 123)

        assertEquals("""{"cmd":"drive","vx":0.2,"vy":-0.1,"wz":0.5,"source":"button","ts":123}""", json)
    }

    @Test
    fun `영상 올리기 토큰 메시지는 문서(guardian-video)와 같은 모양이다 (#200)`() {
        assertEquals("watchout/cars/wo-pi/video/auth", CarProtocol.videoAuthTopic("wo-pi"))
        val json = CarProtocol.videoAuth("tok", "key", "b.appspot.com", "https://db.example", "p1", "a1", 1_796_000_000_000)

        assertEquals(
            """{"token":"tok","api_key":"key","bucket":"b.appspot.com","db_url":"https://db.example",""" +
                """"patient":"p1","alert":"a1","ts":1796000000000}""",
            json,
        )
        // 차가 읽는 parseFlat으로도 그대로 읽힌다
        val m = Json.parseFlat(json)
        assertEquals("p1", m["patient"])
        assertEquals(1_796_000_000_000L, m["ts"])
    }

    // ── 멈춘 까닭·다시 하기 (#269) ──

    @Test
    fun `status의 까닭과 retry를 읽고 없거나 이상하면 없는 것으로 본다`() {
        assertEquals(
            CarStatus("stopped", "막힘", reason = "obstacle", retry = true),
            CarProtocol.parseStatus("""{"state":"stopped","msg":"막힘","reason":"obstacle","retry":true}"""),
        )
        assertEquals(CarStatus("idle", "대기 중"), CarProtocol.parseStatus("""{"state":"idle","msg":"대기 중"}"""))
        val odd = CarProtocol.parseStatus("""{"state":"stopped","msg":"","reason":"","retry":"yes"}""")!!
        assertEquals(null, odd.reason)
        assertEquals(null, odd.retry)
    }

    @Test
    fun `다시 하기 명령은 파이썬과 같은 모양이다`() {
        assertEquals("""{"cmd":"retry","source":"button","ts":5}""", CarProtocol.retry("button", 5))
    }

    @Test
    fun `아는 까닭만 짧은 글자가 있다`() {
        assertEquals("장애물", CarProtocol.stopReasonLabel("obstacle"))
        assertEquals("연결 끊김", CarProtocol.stopReasonLabel("link_lost"))
        assertEquals(null, CarProtocol.stopReasonLabel("battery_low"))
        assertEquals(null, CarProtocol.stopReasonLabel(null))
    }

    @Test
    fun `demo protocol STOP_REASONS 이름마다 글자가 있다 (#269)`() {
        // demo/protocol.py STOP_REASONS와 같은 목록. 한쪽을 바꾸면 같이 바꾼다
        val names = listOf(
            "obstacle", "link_lost", "timeout", "lost_person", "beacon_not_found", "lost_object", "out_of_reach",
            "marker_not_found", "sensor_unavailable", "arm_no_reply", "grab_failed", "stop_unconfirmed", "estop",
            "fall_check", "wheel_stuck",
        )
        names.forEach { assertNotNull(CarProtocol.stopReasonLabel(it), it) }
        assertEquals(null, CarProtocol.stopReasonLabel("arm_unconfirmed")) // 팔 답 이름 stop_unconfirmed로 바꿈
    }
}

