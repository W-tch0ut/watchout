// 낙상 의심·결과를 폰 알림으로 띄운다 (#78·#216). 서비스가 없어도(워치 리스너에서) 띄울 수 있게 서비스 밖에 둔다.
package com.watchout.mobile.emergency

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import com.watchout.mobile.MainActivity

/**
 * 낙상 알림 (채널 "낙상 알림", 중요도 높음). 내용은 [FallRouter]가 정한 [PhoneAlert].
 * 로봇카 연결 서비스가 꺼져 있을 때도 "로봇카에 연결되지 않아 확인하러 못 가요"를 띄워야 해서 따로 뺐다 (#216).
 */
object FallNotifier {
    const val CHANNEL = "fall"
    private const val NOTIFY_ID = 2

    /** 채널을 만든다 (여러 번 불러도 된다) */
    fun createChannel(context: Context) {
        context.getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "낙상 알림", NotificationManager.IMPORTANCE_HIGH))
    }

    /**
     * @param urgent 낙상 의심이 막 왔다 (#275): 잠금 화면·다른 앱 위에서도 앱의 🆘 낙상 화면을 바로 연다(전체 화면 알림).
     *   안드로이드가 허락하지 않으면 보통 알림으로 뜨고, 누르면 같은 화면이 열린다
     */
    fun show(context: Context, alert: PhoneAlert, urgent: Boolean = false) {
        val app = context.applicationContext
        createChannel(app)
        val open = PendingIntent.getActivity(
            app, 0, Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        app.getSystemService(NotificationManager::class.java).notify(
            NOTIFY_ID,
            Notification.Builder(app, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_warning)
                .setContentTitle(alert.title)
                .setContentText(alert.text)
                .setStyle(Notification.BigTextStyle().bigText(alert.text)) // 긴 안내도 펼쳐서 보이게
                .setCategory(Notification.CATEGORY_ALARM)
                .setContentIntent(open)
                .apply { if (urgent) setFullScreenIntent(open, true) }
                .setAutoCancel(true)
                .build(),
        )
    }
}
