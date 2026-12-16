// 명령을 못 보낸 까닭 글 시험 (#300): 폰 버튼이 막혀도 "로봇카 연결 안 됨"으로 남던 것.
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class ForwardResultTest {
    @Test
    fun `보냈으면 까닭이 없고 못 보냈으면 저마다 다른 까닭`() {
        assertEquals("", ForwardResult.SENT.note)
        val notes = ForwardResult.entries.filter { it != ForwardResult.SENT }.map { it.note }
        assertTrue(notes.all { it.isNotBlank() })
        assertEquals(notes.size, notes.toSet().size)
        assertTrue(ForwardResult.FETCH_BUSY.note.contains("물어와"))
        assertTrue(!ForwardResult.CAR_BUSY.note.contains("연결 안 됨"))
    }

    @Test
    fun `폰이 일부러 막은 것만 워치에 알린다`() {
        listOf(ForwardResult.CAR_BUSY, ForwardResult.FETCH_BUSY, ForwardResult.REPEAT, ForwardResult.FALL_ALARM)
            .forEach { assertNotNull(it.watchWhy, it.name) }
        listOf(ForwardResult.SENT, ForwardResult.NOT_CONNECTED, ForwardResult.BUSY)
            .forEach { assertNull(it.watchWhy, it.name) }
    }
}
