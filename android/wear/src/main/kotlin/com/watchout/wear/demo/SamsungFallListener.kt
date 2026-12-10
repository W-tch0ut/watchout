// 갤럭시 워치 기본 낙상 감지(삼성 안전 앱)의 "넘어지셨나요?" 알림을 엿보는 알림 접근 서비스 (#45).
// 알림 id·그룹만 보고(내용은 안 읽음) SamsungFallWatcher의 결정대로 로봇카 보러 오기·낙상 의심을 보낸다.
// act()는 흉내(SamsungFallSim, #141)와 같이 쓴다.
// 이 클래스만 옛 패키지(demo)에 남겨 둔다 (#215): 알림 접근 허용은 서비스 이름(패키지 포함)에 붙어서,
// 옮기면 이미 허용한 워치에서 허용이 풀리고 갤럭시 낙상 연동이 조용히 끊긴다. 나머지 감지 코드는 core 패키지.
package com.watchout.wear.demo

import android.content.ComponentName
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.SamsungFallWatcher.Decision
import com.watchout.wear.core.CollectPauseStore
import com.watchout.wear.core.PhoneLink
import com.watchout.wear.core.WatchOutService
import com.watchout.wear.core.WatchState
import com.watchout.wear.core.onMain

/**
 * 갤럭시 워치 기본 낙상 감지(삼성 안전 앱)의 "넘어지셨나요?" 알림을 엿보는 서비스 (#45).
 *
 * 삼성은 낙상 결과를 다른 앱에 알려 주지 않아서, 사용자가 허용한 **알림 접근** 권한으로 알림만 본다.
 * 무엇을 할지는 [SamsungFallWatcher]가 정한다 (감지 즉시 → 로봇카가 보러 옴, 30초 안에 "괜찮아요" → 취소, 응답 없음 → 보내기).
 * 보내기로 정하면 [WatchOutService.samsungFall]로 넘긴다 → 폰 → 로봇카 카메라 확인 → 보호자 알림(사진).
 *
 * 다른 앱 알림의 **내용(글자)은 읽지 않는다.** 삼성 안전 앱의 알림 id·그룹만 본다 (개인정보).
 */
class SamsungFallListener : NotificationListenerService() {

    private val main = Handler(Looper.getMainLooper())
    private val watcher = SamsungFallWatcher()
    private val check = Runnable { decide(watcher.tick(System.currentTimeMillis())) }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName != SamsungFallWatcher.SAFETY_PKG) return
        val now = System.currentTimeMillis()
        decide(watcher.onPosted(notice(sbn), now))
        watcher.msUntilDecision(now)?.let { wait ->
            main.removeCallbacks(check)
            main.postDelayed(check, wait)
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification, rankingMap: RankingMap, reason: Int) {
        if (sbn.packageName != SamsungFallWatcher.SAFETY_PKG) return
        val decision = watcher.onRemoved(notice(sbn), System.currentTimeMillis(), byClick = reason == REASON_CLICK)
        if (decision == Decision.CANCELLED) main.removeCallbacks(check)
        decide(decision)
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    // ── 내부 도움 함수 ──

    private fun decide(d: Decision) = act(applicationContext, d)

    private fun notice(sbn: StatusBarNotification) = SamsungFallWatcher.Notice(
        pkg = sbn.packageName,
        id = sbn.id,
        group = sbn.notification.group,
        ongoing = sbn.isOngoing,
    )

    companion object {
        private const val TAG = "SamsungFall"

        /** [SamsungFallWatcher]의 결정대로 한다. 진짜 알림([SamsungFallListener])과 흉내([SamsungFallSim])가 같이 쓴다 */
        fun act(context: Context, d: Decision) {
            if (PhoneLink.isGuardian(context)) return // 보호자 워치는 낙상 흐름을 시작하지 않는다 (#113)
            // 도구 앱이 데이터를 모으는 중이면(낙상 시연 등) 로봇카·보호자에게 알리지 않는다 (#236)
            if ((d == Decision.SEND || d == Decision.CHECK) && CollectPauseStore.current(context).isPaused(System.currentTimeMillis())) {
                Log.i(TAG, "삼성 낙상 감지($d): 데이터 모으는 중이라 보내지 않음")
                onMain { WatchState.log("📋 삼성 낙상 감지: 데이터 모으는 중이라 안 보냄") }
                return
            }
            when (d) {
                Decision.SEND -> {
                    Log.i(TAG, "삼성 낙상 감지: 응답 없음 → 로봇카 확인 요청")
                    WatchOutService.samsungFall(context)
                }
                Decision.CHECK -> {
                    Log.i(TAG, "삼성 낙상 감지 → 로봇카가 바로 보러 옴")
                    WatchOutService.samsungCheck(context)
                }
                Decision.CANCELLED -> onMain { WatchState.log("🙆 삼성 낙상 감지: 괜찮아요 (취소)") }
                Decision.NONE -> Unit
            }
        }

        /** 사용자가 이 앱에 알림 접근을 허용했나 (허용하지 않으면 삼성 낙상 감지와 연동되지 않는다) */
        fun isAllowed(context: Context): Boolean {
            val me = ComponentName(context, SamsungFallListener::class.java).flattenToString()
            val allowed = Settings.Secure.getString(context.contentResolver, "enabled_notification_listeners").orEmpty()
            return allowed.split(':').any { it == me }
        }
    }
}
