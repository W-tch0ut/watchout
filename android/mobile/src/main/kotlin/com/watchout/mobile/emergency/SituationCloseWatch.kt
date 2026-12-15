// 환자 폰이 보호자의 [상황 종료]·[직접 신고]를 보고 로봇카에 "팔 접고 집으로"를 보낼지 정한다 (#275).
// 안드로이드·Firebase에 기대지 않아서 PC에서 테스트한다. 듣기·보내기는 CarConnectionService가 한다.
package com.watchout.mobile.emergency

import com.watchout.mobile.alert.CloseReason
import com.watchout.mobile.alert.EmergencyAlert

/**
 * 보호자가 알림을 마무리하면(Firestore `closedReason`) 로봇카에 집 가기를 **한 번만** 보낸다.
 *
 * - 방금([FRESH_MS] 안) 마무리한 알림만 따른다: 앱을 늦게 켰을 때 며칠 전 마무리로 로봇카가 움직이지 않게.
 *   보호자 폰 시계가 아니라 서버 시각(`closedAt`)과 이 폰 시계를 비교한다. 몇 초 어긋나도 되게 앞뒤로 넉넉히 본다
 * - 같은 알림은 한 번만: 목록은 다른 알림이 바뀔 때도 다시 오므로 따른 id를 기억한다.
 *   앱(프로세스)에 하나라 로봇카 연결 서비스가 다시 켜져도 이어진다
 */
class SituationCloseWatch(private val freshMs: Long = FRESH_MS) {
    private val handled = mutableSetOf<String>()

    /** 이 폰(환자)이 스스로 마무리한 알림: 로봇카에는 이미 보냈으니 다시 보내지 않게 기억한다 (#275 🆘 낙상 화면) */
    @Synchronized
    fun markHandled(alertId: String) {
        handled += alertId
    }

    /** [alerts]에서 지금 로봇카에 보낼(방금 마무리했고 아직 안 보낸) 알림. 부르면 보낸 것으로 기억한다 */
    @Synchronized
    fun take(alerts: List<EmergencyAlert>, nowMillis: Long): List<EmergencyAlert> =
        alerts.filter { a ->
            val at = a.closedAtMillis
            a.isClosed && at != null && kotlin.math.abs(nowMillis - at) <= freshMs && a.id !in handled
        }.onEach { handled += it.id }

    companion object {
        /** 이만큼 지난 마무리는 따르지 않는다 */
        const val FRESH_MS = 2 * 60 * 1000L

        /** 🚗 탭 "최근 일"에 남길 한 줄 */
        fun log(alert: EmergencyAlert, sent: Boolean): String {
            val who = alert.closedByName?.ifBlank { null } ?: "보호자"
            val what = when (alert.closedReason) {
                CloseReason.REPORTED -> "🚑 ${who}님이 119에 신고했어요 (시뮬레이션)"
                else -> "✅ ${who}님이 상황을 종료했어요"
            }
            return what + if (sent) " → 로봇카: 팔 접고 집으로" else " (로봇카에 연결되지 않아 집으로 보내지 못했어요)"
        }

        /**
         * 환자 폰 알림. 상황 종료만 띄운다 (2026-12-15 사용자 결정: 직접 신고는 기록·보호자 화면만).
         * 직접 신고면 null
         */
        fun notice(alert: EmergencyAlert): PhoneAlert? {
            if (alert.closedReason != CloseReason.ENDED) return null
            val who = alert.closedByName?.ifBlank { null } ?: "보호자"
            return PhoneAlert("✅ 상황이 끝났어요", "${who}님이 상황을 종료했어요. 로봇카는 팔을 접고 집으로 돌아가요.")
        }
    }
}
