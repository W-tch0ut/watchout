// 쓰러짐 확정 뒤 차가 영상을 서버에 올릴 수 있게 토큰을 받아 차에 넘기는 일 (#200, docs/guardian-video.md).
// 환자 폰: 서버 함수 carVideoToken → MQTT watchout/cars/{id}/video/auth.
package com.watchout.mobile.video

import com.watchout.gesture.CarProtocol
import com.watchout.mobile.emergency.RobotFallOutcome
import kotlinx.coroutines.CancellationException

/**
 * 쓰러짐이 확정되고 보호자 알림을 저장했으면, 그 알림 칸에만 쓸 수 있는 토큰을 받아 차에 넘긴다.
 *
 * - 토큰은 **로그·기록에 남기지 않는다.** 실패해도 앱이 멈추지 않고 기록 한 줄만 남긴다.
 * - Firebase를 직접 부르지 않고 [fetchToken]·[config]로 받아서 PC에서 테스트할 수 있다.
 *
 * @param currentUid 로그인한 환자 uid. 로그아웃 상태면 null
 * @param fetchToken 서버 함수 carVideoToken({alertId})이 준 토큰. 없으면 null, 실패하면 예외
 * @param config 앱의 Firebase 설정 값 ([VideoFirebase.config])
 * @param log 🚗 로봇카 탭 기록에 남기기 (CarHub.log)
 */
class CarVideoAuth(
    private val currentUid: () -> String?,
    private val fetchToken: suspend (alertId: String) -> String?,
    private val config: () -> VideoConfig?,
    private val log: (String) -> Unit,
) {
    /**
     * 낙상 결과 처리가 끝난 뒤 부른다. 알림을 저장한 확정([RobotFallOutcome.Notified] + alertId)일 때만 일한다.
     * @param fallTs 낙상 의심 시각 (차가 맞는 녹화를 고를 때 쓴다)
     * @param publish 차에 보내기 (video/auth 토픽). 못 보냈으면 false
     * @return 차에 보냈으면 true
     */
    suspend fun onFallOutcome(outcome: RobotFallOutcome, fallTs: Long?, publish: (String) -> Boolean): Boolean {
        val alertId = alertIdToSend(outcome) ?: return false
        return try {
            val json = message(alertId, fallTs) ?: run {
                log(FAILED)
                return false
            }
            val sent = publish(json)
            log(if (sent) READY else "$FAILED (로봇카 연결 안 됨)")
            sent
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            log(FAILED) // 예외 글에 토큰이 섞일 수 있어 까닭은 적지 않는다
            false
        }
    }

    /** 차에 보낼 글. 로그인·설정·토큰 중 하나라도 없으면 null */
    private suspend fun message(alertId: String, fallTs: Long?): String? {
        val uid = currentUid() ?: return null
        val ts = fallTs ?: return null
        val c = config() ?: return null
        val token = fetchToken(alertId)?.takeIf { it.isNotBlank() } ?: return null
        return CarProtocol.videoAuth(token, c.apiKey, c.bucket, c.dbUrl, patient = uid, alert = alertId, ts = ts)
    }

    companion object {
        const val READY = "📹 출동 영상을 보호자에게 올릴 준비를 했어요"
        const val FAILED = "⚠ 출동 영상 올리기 준비 실패"

        /** 토큰을 받을 알림 id. 쓰러짐 확정 + 알림 저장 성공일 때만 (확정 아님·무시·로그인 안 함은 null) */
        fun alertIdToSend(outcome: RobotFallOutcome): String? = (outcome as? RobotFallOutcome.Notified)?.alertId
    }
}
