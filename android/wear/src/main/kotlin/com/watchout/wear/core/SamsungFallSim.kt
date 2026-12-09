// 개발자 모드 "갤럭시 낙상 알림 흉내" (#141). 폰 버튼으로 삼성 알림과 같은 정보를 넣어
// 그 뒤 흐름(보러 오기 → 응답 없으면 낙상 의심)을 5초 기다림으로 시험한다. 삼성 SOS는 나가지 않는다.
package com.watchout.wear.core

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.wear.demo.SamsungFallListener

/**
 * 개발자 모드 "갤럭시 낙상 알림 흉내" (#141). 폰 🚗 로봇카 탭 버튼이 [com.watchout.gesture.WatchLink.MSG_SAMSUNG_SIM]으로 부른다.
 *
 * 진짜로 넘어져 삼성 "넘어지셨나요?" 알림을 띄우지 않고, 그 알림과 **같은 알림 정보**(앱·id·그룹)를 [SamsungFallWatcher]에 넣어
 * 그 뒤 흐름(로봇카가 바로 보러 옴 → 응답 없으면 낙상 의심 → 카메라 확인 → 보호자 알림)을 시험한다.
 * 삼성 SOS는 나가지 않는다. 30초 기다림은 [WAIT_MS]로 줄인다.
 * 진짜 알림을 엿보는 부분([SamsungFallListener.onNotificationPosted])은 시험하지 않으니, 삼성 업데이트 뒤에는 한 번 실제로 넘어져 확인한다.
 */
object SamsungFallSim {
    /** 흉내에서 "응답 없음"으로 볼 때까지 기다리는 시간 (진짜는 30초) */
    const val WAIT_MS = 5_000L

    /** "괜찮아요" 흉내에서 알림이 사라지기까지 */
    private const val ANSWER_MS = 2_000L

    private val main = Handler(Looper.getMainLooper())

    private val notice = SamsungFallWatcher.Notice(
        pkg = SamsungFallWatcher.SAFETY_PKG,
        id = SamsungFallWatcher.PROMPT_ID,
        group = SamsungFallWatcher.PROMPT_GROUP,
        ongoing = false,
    )

    /** @param answerOk true면 2초 뒤 "괜찮아요"를 누른 것처럼, false면 5초 동안 응답 없음 */
    fun start(context: Context, answerOk: Boolean) {
        val app = context.applicationContext
        main.post {
            main.removeCallbacksAndMessages(null)
            val w = SamsungFallWatcher(waitMs = WAIT_MS)
            WatchState.log("🧪 갤럭시 낙상 알림 흉내 (" + if (answerOk) "괜찮아요)" else "응답 없음 ${WAIT_MS / 1000}초)")
            SamsungFallListener.act(app, w.onPosted(notice, System.currentTimeMillis()))
            if (answerOk) {
                main.postDelayed({ SamsungFallListener.act(app, w.onRemoved(notice, System.currentTimeMillis(), byClick = false)) }, ANSWER_MS)
            } else {
                main.postDelayed({ SamsungFallListener.act(app, w.tick(System.currentTimeMillis())) }, WAIT_MS)
            }
        }
    }
}
