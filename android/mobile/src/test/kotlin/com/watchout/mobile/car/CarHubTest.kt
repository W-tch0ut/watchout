// CarHub 시험: 로봇카 status 문구를 기록에 남기는 규칙 (#142), 워치에 연결 상태를 다시 알릴지 (#260).
package com.watchout.mobile.car

import com.watchout.gesture.CarInfo
import com.watchout.gesture.LinkState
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
        CarHub.driving = false
    }

    @Test
    fun `조종 중에는 움직임과 멈춤 답을 빼고 장애물만 남긴다 (#281)`() {
        CarHub.driving = true
        assertFalse(CarHub.logCarStatus("🎮 조종 중", "moving"))
        assertFalse(CarHub.logCarStatus("멈췄어요", "idle"))
        assertTrue(CarHub.logCarStatus("🚧 앞에 장애물이 있어 앞으로 못 가요", "stopped"))
        assertFalse(CarHub.logCarStatus("🎮 조종 중", "moving"))
        // 사이에 뺀 답이 있어도 같은 장애물 알림은 한 번만
        assertFalse(CarHub.logCarStatus("🚧 앞에 장애물이 있어 앞으로 못 가요", "stopped"))
        assertTrue(CarHub.logCarStatus("🆘 넘어짐 확인 중", "checking")) // 낙상 확인은 늘 남긴다
        assertEquals(2, CarHub.events.value.size)

        CarHub.driving = false // 조종이 끝나면 다시 다 남긴다
        assertTrue(CarHub.logCarStatus("대기 중", "idle"))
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

    // ── 워치에 알릴지 (#260) ──

    @Test
    fun `끊긴 동안 이유 문구만 바뀌면 워치에 다시 알리지 않는다`() {
        val before = CarLinkState(LinkState.ERROR, car, "연결 실패: 시간 초과")
        assertFalse(CarLinkState(LinkState.ERROR, car, "연결 실패: 거절됨").changedForWatch(before))
        assertFalse(before.copy().changedForWatch(before)) // 같은 상태를 또 (예전엔 ts 때문에 매번 급한 동기화)
    }

    @Test
    fun `연결 상태·로봇카 state·연결된 동안의 문구·비밀번호 팝업이 바뀌면 알린다`() {
        val connected = CarLinkState(LinkState.CONNECTED, car, "사용자에게 가는 중", carState = "moving")
        assertTrue(CarLinkState(LinkState.ERROR, car, "끊김").changedForWatch(connected))
        assertTrue(connected.copy(carState = "arrived").changedForWatch(connected))
        assertTrue(connected.copy(message = "집 앞으로 가는 중").changedForWatch(connected))
        val error = CarLinkState(LinkState.ERROR, car, "연결 실패")
        assertTrue(error.copy(loginPrompt = LoginPrompt.REQUIRED).changedForWatch(error))
    }

    @Test
    fun `로봇카가 주인 앞이 되거나 벗어나면 워치에 알린다 (#297)`() {
        val connected = CarLinkState(LinkState.CONNECTED, car, "주인 앞에 왔어요", carState = "arrived")
        assertFalse(connected.carAtOwner) // 모르면 주인 앞이 아니다 (빛을 켜는 쪽이 안전)
        val atOwner = connected.copy(carAtOwner = true)
        assertTrue(atOwner.changedForWatch(connected))
        assertTrue(connected.changedForWatch(atOwner))
    }

    private val car = CarInfo("wo-pi", "WatchOut 로봇카", "192.168.0.10", 1883)
}
