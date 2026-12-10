// CollectProtocol·CollectKind 테스트 (#236): 기록 종류 읽기, 찬 손 읽기, 파일 이름, PC에 주는 답(JSON).
package com.watchout.gesture

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class CollectProtocolTest {

    @Test
    fun `기록 종류는 daily gesture fall만 받고 대소문자와 공백은 봐준다`() {
        assertEquals(CollectKind.DAILY, CollectKind.fromId("daily"))
        assertEquals(CollectKind.GESTURE, CollectKind.fromId(" Gesture "))
        assertEquals(CollectKind.FALL, CollectKind.fromId("FALL"))
        assertNull(CollectKind.fromId("walk"))
        assertNull(CollectKind.fromId(""))
        assertNull(CollectKind.fromId(null))
    }

    @Test
    fun `찬 손은 LEFT RIGHT만 받는다`() {
        assertEquals(WearingHand.LEFT, CollectProtocol.parseHand("LEFT"))
        assertEquals(WearingHand.RIGHT, CollectProtocol.parseHand("right"))
        assertNull(CollectProtocol.parseHand("both"))
    }

    @Test
    fun `파일 이름은 collect, 종류, 시각을 밑줄 두 개로 잇는다`() {
        assertEquals(
            "collect__daily__20261210-141530.csv",
            CollectProtocol.fileName(CollectKind.DAILY, "20261210-141530"),
        )
    }

    @Test
    fun `기록 중 상태 답에는 종류, 파일, 시작 시각, 표시 수가 이 순서로 들어간다`() {
        val json = CollectProtocol.statusJson(
            CollectStatus(
                recording = true,
                kind = CollectKind.FALL,
                file = "collect__fall__20261210-141530.csv",
                startedMs = 1_796_000_000_000,
                marks = 3,
                lastFile = "collect__daily__20261210-100000.csv",
            ),
        )

        assertEquals(
            """{"recording":true,"kind":"fall","file":"collect__fall__20261210-141530.csv",""" +
                """"started_ms":1796000000000,"marks":3}""",
            json,
        )
    }

    @Test
    fun `쉬는 중 상태 답은 마지막 파일만 붙인다`() {
        assertEquals("""{"recording":false}""", CollectProtocol.statusJson(CollectStatus(recording = false)))
        assertEquals(
            """{"recording":false,"last_file":"collect__daily__x.csv"}""",
            CollectProtocol.statusJson(CollectStatus(recording = false, lastFile = "collect__daily__x.csv")),
        )
    }

    @Test
    fun `상태 답은 PC가 다시 읽을 수 있는 JSON이다`() {
        val parsed = Json.parseFlat(
            CollectProtocol.statusJson(
                CollectStatus(true, CollectKind.DAILY, "collect__daily__a.csv", 12L, 0),
            ),
        )

        assertEquals(true, parsed["recording"])
        assertEquals("daily", parsed["kind"])
        assertEquals(12L, parsed["started_ms"])
        assertEquals(0L, parsed["marks"])
    }

    @Test
    fun `오류 답은 error 하나이고 따옴표는 이스케이프한다`() {
        assertEquals("""{"error":"kind \"x\"를 몰라요"}""", CollectProtocol.errorJson("kind \"x\"를 몰라요"))
    }
}
