// 데이터 모으기(#236) 동안 실제 워치 앱의 감지를 쉬는 상태: 저장(SharedPreferences), 화면 상태, "데이터 모으는 중" 알림.
// 도구 앱의 방송(CollectPauseReceiver)이 쉬기·다시 켜기를 부르고, 센서 쪽(DetectionPipeline)은 DetectionSettings로 같은 값을 본다.
package com.watchout.wear.core

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.watchout.gesture.CollectPause
import com.watchout.wear.MainActivity
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 도구 앱이 데이터를 모으는 동안 실제 앱의 제스처·낙상 감지를 쉰다 (#236). **메인 스레드에서만** 부른다.
 *
 * - 쉬는 끝 시각은 감지 설정과 같은 SharedPreferences([WatchOutService.PREFS])의 [KEY_UNTIL]에 둔다.
 *   그래서 감지 서비스가 죽었다 다시 켜져도 쉬기가 이어지고, [DetectionSettings]가 바뀐 값을 바로 읽는다.
 * - 쉬는 동안 "📋 데이터 모으는 중" 알림을 띄운다(누르면 앱이 열림). 알림은 끝 시각에 저절로 사라진다(setTimeoutAfter).
 * - 끝 시각이 지나면 다시 켜기를 못 받아도 감지가 돌아온다(센서 쪽이 샘플마다 시각을 본다). 화면 상태·기록은
 *   이 프로세스가 살아 있으면 끝 시각에 [refresh]로 맞춘다.
 * - 받은 끝 시각은 믿지 않는다: 지난 값은 무시, 지금 + 3시간보다 멀면 3시간으로 자른다 ([CollectPause]).
 */
object CollectPauseStore {

    /** 쉬는 끝 시각 (벽시계 epoch ms, 0이면 쉬지 않음) */
    const val KEY_UNTIL = "collect_pause_until"
    private const val TAG = "WatchOutCollect"

    private val main = Handler(Looper.getMainLooper())
    private var appContext: Context? = null
    private val expire = Runnable { appContext?.let(::refresh) }

    /** 저장된 쉬기 상태 (지났으면 쉬지 않음) */
    fun current(context: Context): CollectPause =
        CollectPause.restore(System.currentTimeMillis(), prefs(context).getLong(KEY_UNTIL, 0L))

    /** [requestedUntilMs]까지 쉰다 (지난 값은 무시, 너무 멀면 3시간으로 자름) */
    fun pause(context: Context, requestedUntilMs: Long) {
        val now = System.currentTimeMillis()
        val next = current(context).pause(now, requestedUntilMs)
        if (!next.isPaused(now)) {
            Log.w(TAG, "감지 쉬기 요청을 무시함: 끝 시각이 이미 지났어요")
            return
        }
        save(context, next)
    }

    /** 바로 다시 감지한다 */
    fun resume(context: Context) = save(context, CollectPause.NONE)

    /** 저장된 값에 맞춰 화면 상태·알림·끝 시각 예약을 맞춘다 (앱을 열 때, 끝 시각이 됐을 때) */
    fun refresh(context: Context) {
        val app = context.applicationContext
        appContext = app
        val now = System.currentTimeMillis()
        val p = current(app)
        val was = WatchState.collectPausedUntil
        main.removeCallbacks(expire)
        if (p.isPaused(now)) {
            WatchState.collectPausedUntil = p.untilMs
            if (was != p.untilMs) WatchState.log("📋 데이터 모으는 중: 제스처·낙상 감지 멈춤 (${clock(p.untilMs)}까지)")
            showNotification(app, p, now)
            main.postDelayed(expire, p.remainingMs(now))
        } else {
            WatchState.collectPausedUntil = null
            if (was != null) WatchState.log("▶ 데이터 모으기 끝: 제스처·낙상 감지 다시 켬")
            app.getSystemService(NotificationManager::class.java).cancel(Notifications.ID_COLLECT_PAUSE)
        }
    }

    // ── 내부 도움 함수 ──

    private fun save(context: Context, p: CollectPause) {
        // commit: 방송을 받은 뒤 프로세스가 바로 끝나도 값이 남게 바로 쓴다 (작은 값 하나)
        prefs(context).edit().putLong(KEY_UNTIL, p.untilMs).commit()
        refresh(context)
    }

    private fun prefs(context: Context) = context.getSharedPreferences(WatchOutService.PREFS, Context.MODE_PRIVATE)

    private fun showNotification(context: Context, p: CollectPause, now: Long) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(Notifications.CH_COLLECT_PAUSE, "데이터 모으기 중 감지 멈춤", NotificationManager.IMPORTANCE_LOW),
        )
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val n = Notification.Builder(context, Notifications.CH_COLLECT_PAUSE)
            .setSmallIcon(android.R.drawable.ic_media_pause)
            .setContentTitle("📋 데이터 모으는 중")
            .setContentText("제스처·낙상 감지 멈춤 (${clock(p.untilMs)}까지)")
            .setOngoing(true)
            .setContentIntent(open)
            .setTimeoutAfter(p.remainingMs(now)) // 끝 시각에 저절로 사라진다 (프로세스가 죽어 있어도)
            .build()
        // 알림 권한이 없으면 안 보일 뿐 쉬기는 그대로 한다
        runCatching { nm.notify(Notifications.ID_COLLECT_PAUSE, n) }
            .onFailure { Log.w(TAG, "알림을 못 띄움: ${it.message}") }
    }

    private fun clock(epochMs: Long) = SimpleDateFormat("HH:mm", Locale.ROOT).format(Date(epochMs))
}
