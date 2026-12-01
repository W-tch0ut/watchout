package com.watchout.mobile.onboarding

import android.content.Context
import androidx.core.content.edit
import com.watchout.mobile.sms.SmsSettings

/**
 * 처음 앱을 켠 본인(환자)에게 탭을 하나씩 소개하고 **직접 해 보게** 하는 튜토리얼 (#110).
 *
 * 보호자·응급 문자는 응급 때 꼭 필요해서 **마쳐야 다음으로** 넘어간다.
 * 로봇카·제스처는 기기가 옆에 없을 수 있어 **건너뛸 수 있다** (나중에 탭에서 하면 된다).
 */
enum class OnboardingStep(
    val title: String,
    val guide: String,
    val required: Boolean,
) {
    WELCOME(
        "WatchOut에 오신 걸 환영해요 🐶",
        "평소엔 워치로 로봇카와 놀고, 넘어지면 로봇카가 확인해서 가족에게 알려요.\n응급 때 꼭 필요한 것부터 함께 설정해요.",
        required = false,
    ),
    GUARDIANS(
        "1. 보호자 등록 (필수)",
        "넘어졌을 때 연락받을 가족을 한 명 이상 등록해 주세요. 아래 '보호자 추가' 버튼을 누르세요.",
        required = true,
    ),
    SMS(
        "2. 응급 문자 (필수)",
        "가족과 119가 찾아올 수 있게 이름과 주소를 적고 저장해 주세요. 복용 약은 적지 않아도 돼요.",
        required = true,
    ),
    CAR(
        "3. 로봇카 연결",
        "같은 Wi-Fi에서 로봇카를 찾아 연결해요. 로봇카가 옆에 없으면 건너뛰고 나중에 해도 돼요.",
        required = false,
    ),
    GESTURES(
        "4. 내 제스처",
        "워치를 차고 '이리 와' 같은 손짓을 등록해요. 워치가 없으면 건너뛰어도 돼요.",
        required = false,
    ),
}

/** 필수 단계를 마쳤는지 보는 데 필요한 지금 상태 */
data class OnboardingFacts(val guardianCount: Int, val savedSms: SmsSettings)

/** 다음으로 넘어갈 수 있는지, 없으면 왜 안 되는지 (순수 함수라 PC에서 테스트한다) */
object OnboardingRules {
    fun blocker(step: OnboardingStep, facts: OnboardingFacts): String? = when (step) {
        OnboardingStep.GUARDIANS ->
            if (facts.guardianCount == 0) "보호자를 한 명 이상 등록해야 다음으로 갈 수 있어요" else null
        OnboardingStep.SMS -> when {
            facts.savedSms.name.isBlank() -> "이름을 적고 저장해 주세요"
            facts.savedSms.address.isBlank() -> "주소를 적고 저장해 주세요"
            else -> null
        }
        else -> null
    }

    fun next(step: OnboardingStep): OnboardingStep? = OnboardingStep.entries.getOrNull(step.ordinal + 1)

    fun previous(step: OnboardingStep): OnboardingStep? = OnboardingStep.entries.getOrNull(step.ordinal - 1)

    /** 건너뛰기 버튼을 보여줄까 (필수 단계와 첫 인사는 아니다) */
    fun canSkip(step: OnboardingStep): Boolean = !step.required && step != OnboardingStep.WELCOME
}

/** 튜토리얼을 마쳤는지 계정(uid)마다 기억한다 */
interface OnboardingStore {
    fun isDone(uid: String): Boolean
    fun setDone(uid: String, done: Boolean)
}

/** 폰 안에 저장한다. 폰을 바꾸면 다시 보인다 (그때 백업 불러오기를 안내할 수 있어 좋다) */
class PrefsOnboardingStore(context: Context) : OnboardingStore {
    private val prefs = context.getSharedPreferences("onboarding", Context.MODE_PRIVATE)

    override fun isDone(uid: String) = prefs.getBoolean("done:$uid", false)

    override fun setDone(uid: String, done: Boolean) = prefs.edit { putBoolean("done:$uid", done) }
}
