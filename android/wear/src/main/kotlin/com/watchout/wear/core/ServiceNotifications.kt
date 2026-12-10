// 감지 서비스(WatchOutService)의 알림: 계속 떠 있는 "연결됨" 알림과 낙상 알림("괜찮아요" 버튼·전체 화면 팝업).
package com.watchout.wear.core

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import com.watchout.wear.MainActivity

/** 감지 서비스의 알림: 계속 떠 있는 알림과 낙상 알림 ([WatchOutService]) */
class ServiceNotifications(private val context: Context) {

    private val nm = context.getSystemService(NotificationManager::class.java)

    fun createChannels() {
        nm.createNotificationChannel(NotificationChannel(Notifications.CH_ONGOING, "로봇카 연결", NotificationManager.IMPORTANCE_LOW))
        nm.createNotificationChannel(
            NotificationChannel(Notifications.CH_FALL, "낙상 알림", NotificationManager.IMPORTANCE_HIGH).apply { enableVibration(true) },
        )
    }

    fun ongoing(text: String): Notification =
        Notification.Builder(context, Notifications.CH_ONGOING)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentTitle("WatchOut")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(openAppIntent())
            .build()

    /** 낙상 알림. [withCancel]이면 "괜찮아요" 버튼과 전체 화면 팝업을 붙인다 */
    fun notifyFall(title: String, text: String, withCancel: Boolean) {
        val b = Notification.Builder(context, Notifications.CH_FALL)
            .setSmallIcon(android.R.drawable.stat_sys_warning)
            .setContentTitle(title)
            .setContentText(text)
            .setCategory(Notification.CATEGORY_ALARM)
            .setContentIntent(openAppIntent())
            .setAutoCancel(true)
        if (withCancel) {
            // 앱 화면이 꺼져 있어도 "괜찮으세요?" 팝업(앱 화면)을 바로 띄운다.
            // 권한이 없는 기기에서는 일반 알림(헤드업)으로 대신 뜬다.
            b.setFullScreenIntent(openAppIntent(), true)
            val cancel = PendingIntent.getService(
                context, 1, WatchOutService.cancelFallIntent(context),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            b.addAction(Notification.Action.Builder(null, "괜찮아요", cancel).build())
        }
        nm.notify(Notifications.ID_FALL, b.build())
    }

    fun cancelFall() = nm.cancel(Notifications.ID_FALL)

    private fun openAppIntent(): PendingIntent = PendingIntent.getActivity(
        context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
}
