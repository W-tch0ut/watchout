// ServiceStartPlan 테스트: 포그라운드 시작 요청은 끌 때도 먼저 포그라운드로 올린다 (#242 ForegroundServiceDidNotStartInTimeException).
package com.watchout.gesture

import com.watchout.gesture.ServiceStartPlan.Request
import com.watchout.gesture.ServiceStartPlan.Step
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class ServiceStartPlanTest {
    @Test
    fun `포그라운드 시작 요청은 켜 둘 때면 올리고 감지한다`() {
        assertEquals(Step.FOREGROUND_AND_RUN, ServiceStartPlan.decide(Request.START, shouldRun = true, ready = false))
    }

    @Test
    fun `포그라운드 시작 요청은 켜 둘 때가 아니어도 먼저 올린 뒤 끈다`() {
        // 요청과 서비스 시작 사이에 보호자 모드가 되거나 낙상 감지를 꺼도 startForeground 없이 끝나면 안 된다
        for (ready in listOf(true, false)) {
            assertEquals(Step.FOREGROUND_THEN_STOP, ServiceStartPlan.decide(Request.START, shouldRun = false, ready = ready))
        }
    }

    @Test
    fun `시스템이 다시 켰을 때는 켜 둘 때만 올리고 아니면 그냥 끈다`() {
        assertEquals(Step.FOREGROUND_AND_RUN, ServiceStartPlan.decide(Request.RESTART, shouldRun = true, ready = false))
        assertEquals(Step.STOP, ServiceStartPlan.decide(Request.RESTART, shouldRun = false, ready = false))
    }

    @Test
    fun `돌고 있는 서비스에 보낸 일은 준비가 끝났을 때만 한다`() {
        assertEquals(Step.DO_WORK, ServiceStartPlan.decide(Request.WORK, shouldRun = true, ready = true))
        assertEquals(Step.DO_WORK, ServiceStartPlan.decide(Request.WORK, shouldRun = false, ready = true))
        assertEquals(Step.STOP, ServiceStartPlan.decide(Request.WORK, shouldRun = true, ready = false))
    }
}
