// DevMode 시험: 빌드별 시작 값과 제목 누르기 안내 문구 (#139, #254).
package com.watchout.mobile.dev

import com.watchout.mobile.BuildConfig
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/**
 * 개발자 모드. 누르는 횟수 세기는 [com.watchout.gesture.TapCounter] 테스트가 본다.
 * 사용자용(user)·개발자용(dev) 빌드 모두에서 돈다 (CI: testUserDebugUnitTest, testDevDebugUnitTest).
 */
class DevModeTest {

    @Test
    fun `개발자용 빌드에만 개발자 모드가 있고 켜진 채로 시작한다`() {
        assertEquals(BuildConfig.FLAVOR == "dev", DevMode.available)
        assertEquals(DevMode.available, DevMode.on.value)
    }

    @Test
    fun `개발자용 빌드는 저장된 값이 없으면 켜짐, 일반 모드를 골랐으면 그대로`() {
        assertTrue(DevMode.startsOn(available = true, saved = null))
        assertTrue(DevMode.startsOn(available = true, saved = true))
        assertFalse(DevMode.startsOn(available = true, saved = false))
    }

    @Test
    fun `사용자용 빌드는 저장된 값과 상관없이 늘 꺼짐`() {
        assertFalse(DevMode.startsOn(available = false, saved = null))
        assertFalse(DevMode.startsOn(available = false, saved = true))
    }

    @Test
    fun `처음 몇 번은 조용하다`() {
        assertNull(DevMode.tapMessage(left = 6, onNow = true))
        assertNull(DevMode.tapMessage(left = 4, onNow = true))
    }

    @Test
    fun `3번 남았을 때부터 어느 모드로 바뀌는지 알린다`() {
        assertEquals("3번 더 누르면 일반 모드", DevMode.tapMessage(left = 3, onNow = true))
        assertEquals("1번 더 누르면 개발자 모드", DevMode.tapMessage(left = 1, onNow = false))
    }

    @Test
    fun `다 누르면 어느 모드가 됐는지 알린다`() {
        assertEquals("🛠 개발자 모드로 바꿨어요", DevMode.tapMessage(left = 0, onNow = true))
        assertEquals("일반 모드로 바꿨어요 (사용자 화면). 제목을 7번 누르면 돌아와요", DevMode.tapMessage(left = 0, onNow = false))
    }
}
