// CarHub 시험: 로봇카 status 문구를 기록에 남기는 규칙 (#142).
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

/** 로봇카 status 문구를 아래 기록에 남기기 (#142): 되풀이·빈 문구는 건너뛴다 */
class CarHubTest {
    @BeforeEach
    fun clear() {
        CarHub.events.value = emptyList()
        CarHub.resetCarStatus()
    }

    @Test
    fun `로봇카 단계 문구가 차례로 기록된다`() {
        assertTrue(CarHub.logCarStatus("집으로 돌아가요"))
        assertTrue(CarHub.logCarStatus("집 앞으로 가는 중"))
        assertTrue(CarHub.logCarStatus("뒤로 주차하는 중"))
        val texts = CarHub.events.value.map { it.substringAfter(' ') }
        assertEquals(listOf("🚗 뒤로 주차하는 중", "🚗 집 앞으로 가는 중", "🚗 집으로 돌아가요"), texts)
    }

    @Test
    fun `같은 문구가 되풀이되면 한 번만, 빈 문구는 남기지 않는다`() {
        assertTrue(CarHub.logCarStatus("집 마커를 보는 중"))
        assertFalse(CarHub.logCarStatus("집 마커를 보는 중"))
        assertFalse(CarHub.logCarStatus("  "))
        assertEquals(1, CarHub.events.value.size)
    }

    @Test
    fun `다시 연결하면 같은 문구도 다시 남긴다`() {
        CarHub.logCarStatus("집에 도착했어요")
        CarHub.resetCarStatus()
        assertTrue(CarHub.logCarStatus("집에 도착했어요"))
    }

    @Test
    fun `기록은 최근 20개까지`() {
        repeat(25) { CarHub.logCarStatus("단계 $it") }
        assertEquals(20, CarHub.events.value.size)
        assertTrue(CarHub.events.value.first().endsWith("단계 24"))
    }
}
