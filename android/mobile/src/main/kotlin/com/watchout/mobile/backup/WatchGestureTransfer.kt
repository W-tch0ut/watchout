// [GestureTransfer]의 실제 구현 (#110): 워치 제스처를 Data Layer 메시지로 통째로 받고 넣는다.

package com.watchout.mobile.backup

import android.content.Context
import com.watchout.gesture.WatchLink
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.WatchBridge
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 워치 제스처를 Data Layer 메시지로 통째로 받고 넣는다 (#110).
 * 받기: [WatchLink.MSG_GESTURES_EXPORT]를 보내고, 워치가 [WatchLink.MSG_GESTURES_DATA]로 답하면
 * [com.watchout.mobile.car.WatchMessageListener]가 [CarHub.gestureExport]에 넣는다. 그 값을 기다린다.
 */
class WatchGestureTransfer(context: Context) : GestureTransfer {
    private val app = context.applicationContext

    override suspend fun exportFromWatch(): String? {
        CarHub.gestureExport.value = null
        if (!WatchBridge.send(app, WatchLink.MSG_GESTURES_EXPORT, "")) return null // 연결된 워치 없음
        val text = withTimeoutOrNull(WAIT_MS) { CarHub.gestureExport.filterNotNull().first() }
        return text?.takeIf { it != WatchLink.GESTURES_TOO_BIG }
    }

    override suspend fun importToWatch(json: String): Boolean = WatchBridge.send(app, WatchLink.MSG_GESTURES_IMPORT, json)

    private companion object {
        const val WAIT_MS = 8_000L
    }
}
