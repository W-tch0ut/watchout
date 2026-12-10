// FallPush 시험: FCM data 읽기와 알림 글자 (#77).
package com.watchout.mobile.push

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class FallPushTest {

    // 서버(firebase/functions/fallPush.js buildFallData)가 보내는 모양과 같다
    private val robot = mapOf(
        "type" to "fall_alert",
        "patientUid" to "p1",
        "alertId" to "a1",
        "patientName" to "김은진",
        "source" to "robot",
        "moving" to "false",
    )

    @Test
    fun `로봇 알림을 읽고 제목·본문을 만든다`() {
        val push = FallPush.parse(robot)!!
        assertEquals("p1", push.patientUid)
        assertEquals("a1", push.alertId)
        assertEquals(false, push.moving)
        assertFalse(push.isTest)
        assertEquals("🚨 김은진님 쓰러짐 확인", push.title)
        assertEquals("움직임 없음 · 눌러서 사진과 상황을 확인하세요", push.body)
    }

    @Test
    fun `테스트 알림은 제목에 테스트 표시`() {
        val push = FallPush.parse(robot + ("source" to "test"))!!
        assertTrue(push.isTest)
        assertTrue(push.title.endsWith("[테스트]"))
    }

    @Test
    fun `로봇카가 확인하지 못한 낙상 의심은 쓰러짐 확인이라고 하지 않는다 (#224)`() {
        val push = FallPush.parse(robot - "moving" + ("source" to "unchecked"))!!
        assertTrue(push.unchecked)
        assertFalse(push.isTest)
        assertEquals("⚠ 김은진님 낙상 의심 (로봇카가 확인하지 못함)", push.title)
        assertFalse(push.body.contains("사진"))
    }

    @Test
    fun `움직임 값이 없으면 본문에 넣지 않는다`() {
        val push = FallPush.parse(robot - "moving")!!
        assertNull(push.moving)
        assertEquals("눌러서 사진과 상황을 확인하세요", push.body)
    }

    @Test
    fun `이름이 없으면 가족, 길면 20자`() {
        assertEquals(FallPush.UNKNOWN_NAME, FallPush.parse(robot - "patientName")!!.patientName)
        assertEquals(20, FallPush.parse(robot + ("patientName" to "가".repeat(30)))!!.patientName.length)
    }

    @Test
    fun `낙상 푸시가 아니거나 필수 값이 없으면 무시`() {
        assertNull(FallPush.parse(robot + ("type" to "something_else")))
        assertNull(FallPush.parse(robot - "patientUid"))
        assertNull(FallPush.parse(robot + ("alertId" to " ")))
        assertNull(FallPush.parse(emptyMap()))
    }

    @Test
    fun `같은 알림은 같은 알림 번호`() {
        assertEquals(FallPush.parse(robot)!!.notificationId, FallPush.parse(robot)!!.notificationId)
    }
}
