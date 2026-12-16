// 보호자가 보는 로봇카 활동 기록 한 줄 (#302): 누가(워치·폰·채팅) 어떤 명령을 보냈고 갔는지.
package com.watchout.mobile.activity

/** 명령을 어디서 보냈나. Firestore `origin` 값 */
enum class ActivityOrigin(val firestoreValue: String) {
    /** 워치 손짓·버튼·음성 (기록 글에 무엇인지 적힘) */
    WATCH("watch"),

    /** 폰 🚗 로봇카 탭 버튼 (🛑 강제 정지·🔓 풀기 포함) */
    PHONE("phone"),

    /** 💬 펫 채팅 (폰·워치에서 한 말) */
    CHAT("chat"),
    ;

    companion object {
        /** 모르는 값(새 앱이 쓴 것)은 폰으로 본다 */
        fun fromFirestore(value: String?): ActivityOrigin = entries.firstOrNull { it.firestoreValue == value } ?: PHONE
    }
}

/** 저장할 기록 한 줄 */
data class NewActivity(val text: String, val origin: ActivityOrigin, val ok: Boolean)

/**
 * 저장된 기록 한 줄.
 * @property text 🚗 최근 일과 같은 글 (예: "⌚ 워치 손짓 '부르기' → 이리 와 (⏳ 물어와 중이라 보내지 않음…)")
 * @property ok 로봇카로 보냈나 (막혔거나 연결이 안 돼 못 보냈으면 false)
 * @property createdAtMillis 서버 시각. 방금 써서 아직 모르면 폰 시각으로 어림, 그것도 없으면 null
 */
data class CarActivity(
    val id: String,
    val text: String,
    val origin: ActivityOrigin,
    val ok: Boolean,
    val createdAtMillis: Long?,
)

/** 기록 글 다듬기: 한 줄로, [MAX_TEXT]자까지 (보안 규칙도 같은 길이를 본다) */
object ActivityText {
    const val MAX_TEXT = 120

    fun clean(text: String): String {
        val one = text.replace(Regex("\\s+"), " ").trim()
        return if (one.length <= MAX_TEXT) one else one.take(MAX_TEXT - 1) + "…"
    }
}
