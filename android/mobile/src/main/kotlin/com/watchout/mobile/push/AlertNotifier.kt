// 보호자 폰에 낙상 푸시를 알림창으로 띄운다 (#77). 중요도 높음 채널, 누르면 앱이 열린다.
package com.watchout.mobile.push

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.watchout.mobile.MainActivity

/**
 * 낙상 푸시를 폰 알림창에 띄운다 (#77).
 * 응급이라 "중요도 높음" 채널을 써서 소리·진동과 함께 화면 위에 뜬다.
 * 누르면 앱이 열리고, 보호자 모드라면 바로 받은 알림 목록(사진 포함)이 보인다.
 */
class AlertNotifier(private val context: Context) {

    fun show(push: FallPush) {
        // 안드로이드 13+ 에서 알림 권한을 거절했으면 띄울 수 없다 (보호자 화면에서 권한을 묻는다)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, android.Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        ensureChannel(manager)
        val open = PendingIntent.getActivity(
            context,
            push.notificationId,
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_warning)
            .setContentTitle(push.title)
            .setContentText(push.body)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        manager.notify(push.notificationId, notification)
    }

    private fun ensureChannel(manager: NotificationManager) {
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "가족 응급 알림", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "연결된 가족이 쓰러졌을 때 알려요"
            },
        )
    }

    companion object {
        const val CHANNEL_ID = "family_fall_alerts"
    }
}
