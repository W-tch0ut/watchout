// 갤럭시 워치 기본 낙상 감지(삼성 안전 앱)의 알림을 보고 로봇카를 부를지 정한다 (#45, source "samsung").
// 알림이 뜨면 바로 보러 오기(CHECK), 30초 안에 사라지면 취소, 남아 있으면 낙상 의심 보내기(SEND).
// 알림 글자는 보지 않고 앱·id·그룹만 본다. 안드로이드 없이 PC에서 테스트한다.
package com.watchout.gesture

/**
 * 갤럭시 워치 기본 **낙상 감지**(삼성 안전 앱)의 알림을 보고, 우리 흐름(로봇카 카메라 확인 → 보호자 알림)을 시작할지 정한다.
 *
 * 삼성은 낙상 결과를 다른 앱에 알려 주는 공식 방법이 없어서, 워치에 올라오는 **알림**을 엿본다 (#45).
 * 실제 워치(SM-R935N)에서 조사한 순서:
 * 1. 삼성이 넘어짐을 감지하면 "넘어지셨나요?" 화면과 함께 알림을 올린다
 *    (앱 [SAFETY_PKG], 알림 id [PROMPT_ID], 그룹 [PROMPT_GROUP])
 *    → 우리는 **바로 로봇카가 보러 오게** 한다 ([Decision.CHECK], 강아지처럼. 쓰러져 있을 때만 카메라가 알린다)
 * 2. 그 뒤 약 30초 안에 사용자가 "괜찮아요"를 누르면 삼성이 알림을 지운다 → 우리도 **취소**
 * 3. 30초가 지나도 알림이 남아 있으면 삼성이 SOS로 넘어간다 → 우리도 **로봇카에 낙상 의심을 보낸다**
 *
 * 그래서 CLAUDE.md의 "괜찮아요 취소"는 삼성 화면이 맡는다 (우리 "괜찮으세요? 10초"는 겹치지 않게 띄우지 않는다).
 * 안드로이드에 기대지 않는 순수 로직이라 PC에서 테스트한다. 알림 내용(글자)은 보지 않고 앱·id·그룹만 본다.
 *
 * @param waitMs 알림이 뜬 뒤 이만큼 남아 있으면 보낸다 (삼성 SOS 카운트다운, 조사값 29.6초)
 */
class SamsungFallWatcher(private val waitMs: Long = SAMSUNG_COUNTDOWN_MS) {

    enum class Decision {
        /** 할 일 없음 */
        NONE,

        /** 삼성이 넘어짐을 감지했다 → 로봇카가 바로 보러 온다 ("쿵!" 보러 오기와 같은 길, 알림 없음) */
        CHECK,

        /** 사용자가 응답하지 않았다 → 로봇카에 낙상 의심을 보낸다 */
        SEND,

        /** 사용자가 삼성 화면에서 "괜찮아요"를 눌렀다 → 보내지 않는다 */
        CANCELLED,
    }

    // ── 상태 ──

    /** 지금 지켜보고 있는 "넘어지셨나요?" 알림이 뜬 시각. 없으면 null */
    var promptedAt: Long? = null
        private set

    // ── 공개 API (알림 리스너가 부른다) ──

    /** 알림이 올라왔다 */
    fun onPosted(n: Notice, nowMs: Long): Decision {
        if (!isPrompt(n)) return Decision.NONE
        if (promptedAt != null) return Decision.NONE // 같은 알림이 다시 갱신돼도 처음 시각을 지키고, 한 번만 보러 온다
        promptedAt = nowMs
        return Decision.CHECK
    }

    /**
     * 알림이 사라졌다.
     * @param byClick 사용자가 알림을 눌러서 사라졌다 (화면을 열려고 누른 것이지 "괜찮아요"가 아니다)
     */
    fun onRemoved(n: Notice, nowMs: Long, byClick: Boolean): Decision {
        if (!isPrompt(n) || byClick) return Decision.NONE
        val at = promptedAt ?: return Decision.NONE
        promptedAt = null
        // 기다리는 시간 안에 사라졌다 = 사용자가 응답했다. 그 뒤에 사라진 것은 이미 보냈으므로 무시
        return if (nowMs - at < waitMs) Decision.CANCELLED else Decision.NONE
    }

    /** 시간을 흘려보낸다. 알림이 [waitMs] 동안 남아 있으면 한 번만 [Decision.SEND] */
    fun tick(nowMs: Long): Decision {
        val at = promptedAt ?: return Decision.NONE
        if (nowMs - at < waitMs) return Decision.NONE
        promptedAt = null
        return Decision.SEND
    }

    /** 다음 [tick]까지 기다릴 시간 (지켜보는 알림이 없으면 null) */
    fun msUntilDecision(nowMs: Long): Long? = promptedAt?.let { (it + waitMs - nowMs).coerceAtLeast(0) }

    /** 알림 정보 (안드로이드 StatusBarNotification에서 필요한 것만) */
    data class Notice(val pkg: String, val id: Int, val group: String?, val ongoing: Boolean)

    companion object {
        // ── 삼성 알림 조사값 (SM-R935N) ──

        const val SAFETY_PKG = "com.samsung.android.watch.safety_assistance"
        const val PROMPT_ID = 8383
        const val PROMPT_GROUP = "group_id_tips_notification"

        /** 삼성 SOS 카운트다운 (조사값 29.6초) */
        const val SAMSUNG_COUNTDOWN_MS = 30_000L

        /** 낙상 의심 메시지의 source 값 (폰 문자에 "삼성 낙상 감지"로 쓰인다, [CarProtocol.SOURCE_SAMSUNG]와 같음) */
        const val SOURCE = CarProtocol.SOURCE_SAMSUNG

        /** 삼성 "넘어지셨나요?" 알림인가. 계속 떠 있는(ongoing) "SOS" 알림 등 다른 삼성 알림은 아니다 */
        fun isPrompt(n: Notice): Boolean =
            n.pkg == SAFETY_PKG && !n.ongoing && (n.id == PROMPT_ID || n.group == PROMPT_GROUP)
    }
}
