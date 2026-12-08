// 본인(환자) 첫 실행 튜토리얼 (#110, #113): 단계([OnboardingStep]), 넘어갈 수 있는지 규칙([OnboardingRules]),
// 튜토리얼 완료·워치 사용 여부 저장([OnboardingStore], [PrefsOnboardingStore]).

package com.watchout.mobile.onboarding

import android.content.Context
import androidx.core.content.edit
import com.watchout.mobile.sms.SmsSettings

/**
 * 처음 앱을 켠 본인(환자)에게 탭을 하나씩 소개하고 **직접 해 보게** 하는 튜토리얼 (#110).
 *
 * 보호자·응급 문자는 응급 때 꼭 필요해서 **마쳐야 다음으로** 넘어간다.
 * 로봇카·제스처는 기기가 옆에 없을 수 있어 **건너뛸 수 있다** (나중에 탭에서 하면 된다).
 * 워치를 안 쓰는 사람은 제스처 단계를 빼고, 채팅·음성으로 쓰게 안내한다 (#113).
 */
enum class OnboardingStep(
    val title: String,
    val guide: String,
    val required: Boolean,
) {
    WELCOME(
        "WatchOut에 오신 걸 환영해요 🐶",
        "평소엔 로봇카와 놀고, 넘어지면 로봇카가 확인해서 가족에게 알려요.\n응급 때 꼭 필요한 것부터 함께 설정해요.",
        required = false,
    ),
    WATCH(
        "워치를 쓰시나요?",
        "갤럭시 워치를 차면 손짓으로 부르고, 넘어짐도 워치가 먼저 알아채요. 워치가 없어도 채팅·음성으로 쓸 수 있어요.",
        required = true,
    ),
    GUARDIANS(
        "보호자 등록 (필수)",
        "넘어졌을 때 연락받을 가족을 한 명 이상 등록해 주세요. 아래 '보호자 추가' 버튼을 누르세요.",
        required = true,
    ),
    LINK(
        "보호자 앱 연결",
        "등록한 보호자에게 초대 코드를 알려 줘서 보호자 앱과 연결해요. 보호자가 아직 앱이 없으면 건너뛰고 나중에 설정에서 해도 돼요.",
        required = false,
    ),
    SMS(
        "응급 문자 (필수)",
        "가족과 119가 찾아올 수 있게 이름과 주소를 적고 저장해 주세요. 복용 약은 적지 않아도 돼요.",
        required = true,
    ),
    CAR(
        "로봇카 연결",
        "같은 Wi-Fi에서 [로봇카 찾기]를 눌러 연결해요. 연결되면 다음으로 갈 수 있어요. 로봇카가 옆에 없으면 건너뛰고 나중에 ⚙️ 설정에서 해도 돼요.",
        required = false,
    ),
    GESTURES(
        "내 제스처",
        "워치를 차고 '이리 와' 같은 손짓을 등록해요. 지금 어렵다면 건너뛰어도 돼요.",
        required = false,
    ),
    CHAT(
        "멍멍이와 대화",
        "'이리 와', '휴대폰 가져다줘'처럼 글자나 🎤 목소리로 말해 보세요. 로봇카가 알아듣고 움직여요.",
        required = false,
    ),
}

/**
 * 필수 단계를 마쳤는지 보는 데 필요한 지금 상태
 * @property usesWatch 워치를 쓰는가. 아직 안 골랐으면 null
 */
data class OnboardingFacts(
    val guardianCount: Int,
    val savedSms: SmsSettings,
    val usesWatch: Boolean? = null,
    val carConnected: Boolean = false,
)

/** 다음으로 넘어갈 수 있는지, 없으면 왜 안 되는지 (순수 함수라 PC에서 테스트한다) */
object OnboardingRules {
    /** 이 사용자가 거칠 단계. 워치를 안 쓰면 제스처 단계를 뺀다 */
    fun steps(usesWatch: Boolean?): List<OnboardingStep> =
        OnboardingStep.entries.filter { it != OnboardingStep.GESTURES || usesWatch != false }

    fun blocker(step: OnboardingStep, facts: OnboardingFacts): String? = when (step) {
        OnboardingStep.WATCH -> if (facts.usesWatch == null) "워치를 쓰는지 골라 주세요" else null
        // 로봇카는 연결해야 [다음]. 로봇카가 옆에 없으면 [건너뛰기]
        OnboardingStep.CAR -> if (!facts.carConnected) "로봇카를 연결하면 다음으로 갈 수 있어요 (없으면 건너뛰기)" else null
        OnboardingStep.GUARDIANS ->
            if (facts.guardianCount == 0) "보호자를 한 명 이상 등록해야 다음으로 갈 수 있어요" else null
        OnboardingStep.SMS -> when {
            facts.savedSms.name.isBlank() -> "이름을 적고 저장해 주세요"
            facts.savedSms.address.isBlank() -> "주소를 적고 저장해 주세요"
            else -> null
        }
        else -> null
    }

    fun next(step: OnboardingStep, usesWatch: Boolean?): OnboardingStep? = steps(usesWatch).let { it.getOrNull(it.indexOf(step) + 1) }

    fun previous(step: OnboardingStep, usesWatch: Boolean?): OnboardingStep? =
        steps(usesWatch).let { it.getOrNull(it.indexOf(step) - 1) }

    /** 몇 번째 단계인가 (진행 막대·제목 번호) */
    fun position(step: OnboardingStep, usesWatch: Boolean?): Pair<Int, Int> =
        steps(usesWatch).let { (it.indexOf(step) + 1) to it.size }

    /** 건너뛰기 버튼을 보여줄까 (필수 단계와 첫 인사는 아니다) */
    fun canSkip(step: OnboardingStep): Boolean = !step.required && step != OnboardingStep.WELCOME
}

/** 튜토리얼을 마쳤는지 계정(uid)마다 기억한다 */
interface OnboardingStore {
    fun isDone(uid: String): Boolean
    fun setDone(uid: String, done: Boolean)

    /** 워치를 쓰는가 (#113). 아직 안 골랐으면 null */
    fun usesWatch(uid: String): Boolean?
    fun setUsesWatch(uid: String, uses: Boolean)
}

/** 폰 안에 저장한다. 폰을 바꾸면 다시 보인다 (그때 백업 불러오기를 안내할 수 있어 좋다) */
class PrefsOnboardingStore(context: Context) : OnboardingStore {
    private val prefs = context.getSharedPreferences("onboarding", Context.MODE_PRIVATE)

    override fun isDone(uid: String) = prefs.getBoolean("done:$uid", false)

    override fun setDone(uid: String, done: Boolean) = prefs.edit { putBoolean("done:$uid", done) }

    override fun usesWatch(uid: String): Boolean? =
        if (prefs.contains("watch:$uid")) prefs.getBoolean("watch:$uid", true) else null

    override fun setUsesWatch(uid: String, uses: Boolean) = prefs.edit { putBoolean("watch:$uid", uses) }
}
