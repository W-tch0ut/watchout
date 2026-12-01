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
        assertNull(OnboardingRules.blocker(OnboardingStep.CAR, nothing))
    }

    @Test
    fun `순서는 인사 → 보호자 → 문자 → 로봇카 → 제스처`() {
        val order = generateSequence(OnboardingStep.WELCOME) { OnboardingRules.next(it) }.toList()
        assertEquals(
            listOf(OnboardingStep.WELCOME, OnboardingStep.GUARDIANS, OnboardingStep.SMS, OnboardingStep.CAR, OnboardingStep.GESTURES),
            order,
        )
        assertNull(OnboardingRules.previous(OnboardingStep.WELCOME))
    }
}
