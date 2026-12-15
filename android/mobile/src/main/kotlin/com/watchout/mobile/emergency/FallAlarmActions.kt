// 🆘 낙상 화면의 [✅ 상황 종료]·[🚑 직접 신고]를 환자가 눌렀을 때 하는 일 (#275, 2026-12-15 사용자 결정).
// 안드로이드·Firebase는 넣어 주는 함수로만 써서 PC에서 테스트한다 (AppContainer가 실제 것을 넣는다).
package com.watchout.mobile.emergency

import com.watchout.mobile.alert.CloseReason
import kotlinx.coroutines.CancellationException

/**
 * 환자가 낙상 화면을 끝낸다.
 *
 * 1. 화면을 닫는다 ([FallAlarm.close]). 이미 닫혔으면 아무것도 하지 않는다 (두 번 눌러도 한 번만)
 * 2. 기다리던 로봇카 확인을 잊는다 ([RobotFallHandler.cancelPending]) → 뒤늦게 "쓰러짐 확인"이 와도 보호자에게 알리지 않는다
 * 3. 로봇카에 "팔 접고 집으로"를 보낸다 (보호자 상황 종료와 같은 명령). 로봇카가 낙상 확인 중이면 차가 거절하고, 확인이 끝나면 [GoHomeAfterCheck]가 다시 보낸다
 * 4. 보호자에게 이미 알렸으면 그 알림에 마무리를 남긴다 → 보호자 화면의 빨간 화면·버튼이 사라진다.
 *    이 폰이 남긴 마무리로 로봇카에 또 보내지 않게 [SituationCloseWatch.markHandled]를 먼저 부른다
 *
 * 직접 신고도 **실제 119에는 연락하지 않는다** (기록·화면만, CLAUDE.md).
 *
 * @param sendGoHome 로봇카에 "팔 접고 집으로"를 보낸다. 보냈으면 true
 * @param closeAlert 보호자 알림 [alertId]에 마무리를 남긴다(내 uid·이름으로). 로그인 안 했으면 false, 실패하면 예외
 * @param log 🚗 "최근 일"에 한 줄
 */
class FallAlarmActions(
    private val alarm: FallAlarm,
    private val handler: RobotFallHandler,
    private val closeWatch: SituationCloseWatch,
    private val sendGoHome: () -> Boolean,
    private val closeAlert: suspend (alertId: String, reason: CloseReason) -> Boolean,
    private val log: (String) -> Unit,
) {
    /** @return 화면에 잠깐 보일 결과 한 줄 (이미 닫혀 있었으면 null) */
    suspend fun finish(reason: CloseReason): String? {
        val closed = alarm.close() ?: return null
        handler.cancelPending()
        val sent = sendGoHome()
        log(firstLine(reason, closed.test) + if (sent) " → 로봇카: 팔 접고 집으로" else " (로봇카에 연결되지 않아 집으로 보내지 못했어요)")
        val alertId = closed.alertId ?: return done(reason)
        closeWatch.markHandled(alertId)
        val saved = try {
            closeAlert(alertId, reason)
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            false
        }
        if (!saved) log(SAVE_FAILED)
        return if (saved) done(reason) else "${done(reason)} $SAVE_FAILED"
    }

    companion object {
        const val SAVE_FAILED = "⚠ 보호자 알림에 마무리를 남기지 못했어요 (인터넷 확인)"

        fun firstLine(reason: CloseReason, test: Boolean): String {
            val head = if (test) "[테스트] " else ""
            return head + when (reason) {
                CloseReason.ENDED -> "✅ 상황을 종료했어요"
                CloseReason.REPORTED -> "🚑 119에 신고했어요 (시뮬레이션, 실제로 연락하지 않았어요)"
            }
        }

        private fun done(reason: CloseReason): String = when (reason) {
            CloseReason.ENDED -> "✅ 상황을 종료했어요. 로봇카는 팔을 접고 집으로 가요."
            CloseReason.REPORTED -> "🚑 119 신고를 기록했어요 (시뮬레이션, 실제로 연락하지 않았어요)."
        }
    }
}
