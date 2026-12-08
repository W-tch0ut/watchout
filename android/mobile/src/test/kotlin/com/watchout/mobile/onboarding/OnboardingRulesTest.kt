// [OnboardingRules] 테스트 (#110, #113): 단계 순서와 필수 단계 막기.

package com.watchout.mobile.onboarding

import com.watchout.mobile.sms.SmsSettings
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class OnboardingRulesTest {

    private val nothing = OnboardingFacts(guardianCount = 0, savedSms = SmsSettings())
    private val ready = OnboardingFacts(guardianCount = 1, savedSms = SmsSettings("홍길동", "서울시 어딘가", ""))

    @Test
    fun `보호자가 없으면 보호자 단계를 넘어갈 수 없다`() {
        assertNotNull(OnboardingRules.blocker(OnboardingStep.GUARDIANS, nothing))
        assertNull(OnboardingRules.blocker(OnboardingStep.GUARDIANS, ready))
    }

    @Test
    fun `응급 문자는 이름과 주소를 저장해야 넘어간다 (참고는 선택)`() {
        assertEquals("이름을 적고 저장해 주세요", OnboardingRules.blocker(OnboardingStep.SMS, nothing))
        val noAddress = nothing.copy(savedSms = SmsSettings(name = "홍길동"))
        assertEquals("주소를 적고 저장해 주세요", OnboardingRules.blocker(OnboardingStep.SMS, noAddress))
        assertNull(OnboardingRules.blocker(OnboardingStep.SMS, ready))
    }

    @Test
    fun `로봇카·제스처는 건너뛸 수 있고, 필수 단계는 건너뛸 수 없다`() {
        assertTrue(OnboardingRules.canSkip(OnboardingStep.CAR))
        assertTrue(OnboardingRules.canSkip(OnboardingStep.GESTURES))
        assertFalse(OnboardingRules.canSkip(OnboardingStep.GUARDIANS))
        assertFalse(OnboardingRules.canSkip(OnboardingStep.SMS))
        assertNotNull(OnboardingRules.blocker(OnboardingStep.CAR, nothing)) // 연결해야 [다음]
        assertNull(OnboardingRules.blocker(OnboardingStep.CAR, nothing.copy(carConnected = true)))
    }

    @Test
    fun `워치를 쓰면 제스처 단계가 있고, 안 쓰면 빠진다`() {
        val withWatch = OnboardingRules.steps(usesWatch = true)
        assertEquals(
            listOf(
                OnboardingStep.WELCOME, OnboardingStep.WATCH, OnboardingStep.GUARDIANS, OnboardingStep.LINK, OnboardingStep.SMS,
                OnboardingStep.CAR, OnboardingStep.GESTURES, OnboardingStep.CHAT,
            ),
            withWatch,
        )
        assertFalse(OnboardingStep.GESTURES in OnboardingRules.steps(usesWatch = false))
        assertEquals(OnboardingStep.CHAT, OnboardingRules.next(OnboardingStep.CAR, usesWatch = false))
        assertEquals(OnboardingStep.CAR, OnboardingRules.previous(OnboardingStep.CHAT, usesWatch = false))
        assertNull(OnboardingRules.next(OnboardingStep.CHAT, usesWatch = true))
        assertEquals(7 to 7, OnboardingRules.position(OnboardingStep.CHAT, usesWatch = false))
        assertTrue(OnboardingRules.canSkip(OnboardingStep.LINK)) // 보호자가 아직 앱이 없을 수 있다
        assertEquals(OnboardingStep.LINK, OnboardingRules.next(OnboardingStep.GUARDIANS, usesWatch = true))
    }

    @Test
    fun `워치를 쓰는지 골라야 넘어간다`() {
        assertNotNull(OnboardingRules.blocker(OnboardingStep.WATCH, nothing))
        assertNull(OnboardingRules.blocker(OnboardingStep.WATCH, nothing.copy(usesWatch = false)))
    }
}
