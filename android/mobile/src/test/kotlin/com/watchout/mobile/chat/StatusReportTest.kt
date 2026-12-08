// [StatusReport] 테스트 (#113): 보호자에게 보낼 상태 답장 글.

package com.watchout.mobile.chat

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class StatusReportTest {

    @Test
    fun `로봇카가 연결돼 있으면 곁에 있다고, 상태와 최근 기록을 알려준다`() {
        val r = StatusReport.compose("김왓챳", "초코", carConnected = true, carStatus = "대기 중", lastEvent = "10:30:01 💬 채팅 → 이리 와")
        assertEquals("초코예요. 지금 김왓챳님 곁에 있어요. 로봇카 상태: 대기 중.\n최근 기록: 10:30:01 💬 채팅 → 이리 와", r)
    }

    @Test
    fun `로봇카가 연결돼 있지 않으면 그렇다고 알려준다`() {
        val r = StatusReport.compose("김왓챳", "초코", carConnected = false, carStatus = "", lastEvent = null)
        assertTrue("연결돼 있지 않아요" in r)
        assertTrue("최근 기록" !in r)
    }
}
