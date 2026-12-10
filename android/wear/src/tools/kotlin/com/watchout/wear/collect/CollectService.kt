// "WatchOut 도구" 앱의 데이터 모으기(#236) 포그라운드 서비스.
// CollectSession이 기록하는 동안 앱 프로세스를 살려 두고(알림), CPU를 깨워 둬서 화면이 꺼져도 센서 기록이 이어지게 한다.
package com.watchout.wear.collect

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import com.watchout.wear.ToolsActivity
import com.watchout.wear.core.Notifications

/**
 * 데이터 모으기 기록을 붙잡아 두는 포그라운드 서비스 (health 종류, 실제 앱의 감지 서비스와 같은 종류).
 *
 * 기록 자체(센서 → 파일)는 [CollectSession]의 기록기가 한다. 이 서비스는
 * - "기록 중" 알림을 띄워 앱을 닫아도 프로세스가 죽지 않게 하고,
 * - 화면이 꺼져도 센서가 멈추지 않게 CPU를 깨워 둔다(배터리를 더 쓴다).
 *
 * 시스템이 서비스를 끝내면 기록도 닫는다(파일은 거기까지 남는다). 다시 켜지지 않는다(START_NOT_STICKY):
 * 다시 켜도 파일이 새로 생겨 PC가 모르는 기록이 되기 때문이다.
 */
class CollectService : Service() {

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // startForegroundService로 켜졌으면 무슨 일이 있어도 먼저 포그라운드로 올려야 한다(안 하면 앱이 죽는다)
        val a = CollectSession.active
        val notification = notification(a)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(Notifications.ID_COLLECT, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
            } else {
                startForeground(Notifications.ID_COLLECT, notification)
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "포그라운드 시작이 막힘: ${e.message}")
            CollectSession.stop(this)
            return START_NOT_STICKY
        }
        if (a == null) {
            // 기록이 없는데 켜졌다 (끝난 뒤 늦게 도착한 시작 등)
            stopSelf()
            return START_NOT_STICKY
        }
        holdCpu()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        wakeLock?.let { if (it.isHeld) it.release() }
        // 시스템이 서비스를 끝냈으면 기록도 닫는다 (이미 끝냈으면 아무 일 없음)
        CollectSession.stop(this)
        super.onDestroy()
    }

    // ── 내부 도움 함수 ──

    /**
     * 화면이 꺼져도 센서 값이 계속 오게 CPU를 깨워 둔다. 하루 종일 기록도 있으니 [WAKE_LOCK_MS]까지 쥔다
     * (실수로 안 놓아도 그 뒤에는 풀린다. 그보다 길면 PC가 끊고 새로 시작한다).
     */
    private fun holdCpu() {
        val lock = wakeLock ?: getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "watchout:collect")
            .apply { setReferenceCounted(false) }
            .also { wakeLock = it }
        lock.acquire(WAKE_LOCK_MS)
    }

    private fun notification(a: CollectSession.Active?): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(Notifications.CH_COLLECT, "데이터 모으기", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, ToolsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val b = Notification.Builder(this, Notifications.CH_COLLECT)
            .setSmallIcon(android.R.drawable.ic_menu_save)
            .setOngoing(true)
            .setContentIntent(open)
        if (a == null) return b.setContentTitle("데이터 모으기").build()
        return b.setContentTitle("● 기록 중: ${a.kind.label}")
            .setContentText(a.fileName)
            .setWhen(a.startedMs)
            .setUsesChronometer(true) // 알림에 지난 시간이 저절로 늘어난다
            .build()
    }

    companion object {
        private const val TAG = "WatchOutCollect"
        private const val WAKE_LOCK_MS = 12 * 60 * 60 * 1000L // 12시간

        /**
         * 서비스를 포그라운드로 띄운다.
         * @return 오류 글. 잘 띄웠으면 null
         */
        fun start(context: Context): String? = try {
            context.startForegroundService(Intent(context, CollectService::class.java))
            null
        } catch (e: RuntimeException) {
            // 안드로이드 12+는 앱이 화면에 없을 때 포그라운드 서비스 시작을 막는다
            // (ForegroundServiceStartNotAllowedException). 배터리 최적화에서 빼 두면 막지 않는다:
            // adb shell dumpsys deviceidle whitelist +com.watchout.mobile.tools
            Log.w(TAG, "포그라운드 서비스 시작이 막힘: ${e.message}")
            "백그라운드라 기록 서비스를 못 켰어요. 배터리 최적화 예외(deviceidle whitelist)에 넣거나 도구 앱을 열어 두세요"
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, CollectService::class.java))
        }
    }
}
