// 서비스·리스너처럼 화면이 아닌 곳에서 활동 기록을 남기는 입구 (#302).
package com.watchout.mobile.activity

import android.content.Context
import com.watchout.mobile.WatchOutApp

/** 앱 부품 보관함의 [ActivityRecorder]로 한 줄 남긴다 */
object ActivityLog {
    fun record(context: Context, origin: ActivityOrigin, text: String, ok: Boolean) {
        val app = context.applicationContext as? WatchOutApp ?: return
        app.container.activityRecorder.record(origin, text, ok)
    }
}
