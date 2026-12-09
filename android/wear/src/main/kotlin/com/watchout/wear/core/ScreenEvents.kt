// 화면 켜짐·꺼짐 방송 받기를 한 가지 방법으로 (#215). 낙상 흐름(FallFlow)과 센서 쪽(DetectionPipeline)이 같이 쓴다.
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.IntentFilter
import androidx.core.content.ContextCompat

/**
 * 화면 켜짐·꺼짐(`ACTION_SCREEN_ON`·`ACTION_SCREEN_OFF`) 방송을 받는다. 시스템 방송이라 다른 앱이 보낼 수 없지만,
 * 안드로이드 14+는 등록할 때 내보냄 여부를 꼭 밝혀야 해서 늘 [ContextCompat.RECEIVER_NOT_EXPORTED]로 등록한다 (#215).
 */
object ScreenEvents {
    fun register(context: Context, receiver: BroadcastReceiver, vararg actions: String) {
        val filter = IntentFilter().apply { actions.forEach(::addAction) }
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    /** 등록하지 않았거나 이미 풀었어도 괜찮다 */
    fun unregister(context: Context, receiver: BroadcastReceiver) {
        runCatching { context.unregisterReceiver(receiver) }
    }
}
