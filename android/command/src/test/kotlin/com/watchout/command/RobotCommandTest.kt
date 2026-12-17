// RobotCommand 테스트: 명령 JSON이 CLAUDE.md "명령 메시지 형식"과 글자 하나까지 같은지, 서버 AI 값 검사(fromWire), 짧은 이름.
package com.watchout.command

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

/** 명령 메시지 모양이 #69 이슈(→ #34)에 적힌 형식과 글자 하나까지 같은지 확인한다. */
class RobotCommandTest {

    @Test
    fun `명령별 JSON 형식`() {
        assertEquals("""{"cmd":"stop"}""", RobotCommand.Stop.toJson())
        assertEquals("""{"cmd":"approach","target":"user"}""", RobotCommand.Approach.toJson())
        assertEquals("""{"cmd":"grab","target":"remote"}""", RobotCommand.Grab(GrabTarget.REMOTE).toJson())
        assertEquals("""{"cmd":"turn","angle_deg":-90}""", RobotCommand.Turn(-90).toJson())
        assertEquals("""{"cmd":"move","dist_cm":30}""", RobotCommand.Move(30).toJson())
        assertEquals("""{"cmd":"strafe","dist_cm":-10}""", RobotCommand.Strafe(-10).toJson())
        assertEquals("""{"cmd":"go_home"}""", RobotCommand.GoHome.toJson())
    }

    @Test
    fun `팔 접고 집으로는 go_home에 fold_arm을 붙이고, 서버 값으로는 만들지 않는다 (#275)`() {
        assertEquals("""{"cmd":"go_home","fold_arm":true}""", RobotCommand.GoHomeFoldArm.toJson())
        // 채팅 AI가 fold_arm을 붙여도 보통 집 가기 (보호자만 보낸다)
        assertEquals(RobotCommand.GoHome, RobotCommand.fromWire(mapOf("cmd" to "go_home", "fold_arm" to true)))
    }

    @Test
    fun `서버 값 검사는 옆걸음·집 가기도 받고 범위를 자른다`() {
        assertEquals(RobotCommand.Strafe(15), RobotCommand.fromWire(mapOf("cmd" to "strafe", "dist_cm" to 40L)))
        assertEquals(RobotCommand.Strafe(-15), RobotCommand.fromWire(mapOf("cmd" to "strafe", "dist_cm" to -99.0)))
        assertEquals(null, RobotCommand.fromWire(mapOf("cmd" to "strafe", "dist_cm" to 0L)))
        assertEquals(RobotCommand.GoHome, RobotCommand.fromWire(mapOf("cmd" to "go_home")))
        assertEquals(null, RobotCommand.fromWire(mapOf("cmd" to "fly")))
    }

    @Test
    fun `짧은 이름`() {
        assertEquals("이리 와", RobotCommand.Approach.label)
        assertEquals("리모컨 가져오기", RobotCommand.Grab(GrabTarget.REMOTE).label)
        assertEquals("뒤로 돌기", RobotCommand.Turn(180).label)
        assertEquals("오른쪽으로 돌기", RobotCommand.Turn(-90).label)
        assertEquals("뒤로 30cm", RobotCommand.Move(-30).label)
        assertEquals("왼쪽 옆걸음 10cm", RobotCommand.Strafe(10).label)
        assertEquals("제자리로", RobotCommand.GoHome.label)
    }

    @Test
    fun `물건 영문 이름`() {
        assertEquals(
            listOf("phone", "medicine", "remote", "glasses", "cup"),
            GrabTarget.entries.map { it.id },
        )
    }

    @Test
    fun `CommandSender는 받은 명령을 그대로 넘긴다`() {
        val sent = mutableListOf<String>()
        val sender = CommandSender { sent += it.toJson() }

        sender.send(RobotCommand.Stop)

        assertEquals(listOf("""{"cmd":"stop"}"""), sent)
    }

    @Test
    fun `재롱잔치 형식과 서버 값 검사 (#252)`() {
        assertEquals("""{"cmd":"show","name":"dance"}""", RobotCommand.Show(ShowKind.DANCE).toJson())
        assertEquals("""{"cmd":"show","name":"dance2"}""", RobotCommand.Show(ShowKind.DANCE2).toJson())
        assertEquals("재롱 1", RobotCommand.Show(ShowKind.DANCE).label)
        assertEquals("재롱 2", RobotCommand.Show(ShowKind.DANCE2).label)
        assertEquals(RobotCommand.Show(ShowKind.DANCE2), RobotCommand.fromWire(mapOf("cmd" to "show", "name" to "dance2")))
        assertEquals(RobotCommand.Show(ShowKind.DANCE), RobotCommand.fromWire(mapOf("cmd" to "show"))) // 이름 없으면 춤
        assertEquals(null, RobotCommand.fromWire(mapOf("cmd" to "show", "name" to "moonwalk")))
        assertEquals(listOf("dance", "dance2"), ShowKind.entries.map { it.id }) // demo/protocol.py SHOW_NAMES와 같다
    }

    @Test
    fun `물어와 JSON은 버튼과 같은 grab + game fetch (#325)`() {
        assertEquals("""{"cmd":"grab","target":"remote","game":"fetch"}""", RobotCommand.FetchGame.toJson())
        assertEquals("물어와", RobotCommand.FetchGame.label)
    }
}
