// "WatchOut 도구" 앱의 데이터 모으기(#236): 기록하는 동안 같은 워치의 실제 앱(com.watchout.mobile)에
// 제스처·낙상 감지를 쉬라고 알린다. 일상 손짓이 "이리 와"로 잡히거나 낙상 시연이 진짜 응급 흐름을 부르지 않게.
package com.watchout.wear.collect

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.util.Log
import com.watchout.gesture.CollectPause
import com.watchout.gesture.CollectProtocol

/**
 * 실제 앱에 감지 쉬기·다시 켜기를 보낸다 (받는 곳: 실제 앱의 `CollectPauseReceiver`).
 *
 * - 받는 곳을 콕 집어(명시적 방송) 보낸다. 실제 앱이 한 번도 안 열렸어도(멈춘 앱) 받게 [Intent.FLAG_INCLUDE_STOPPED_PACKAGES].
 * - 받는 쪽은 COLLECT_PAUSE 권한(signature)을 가진 앱의 방송만 받는다. 두 앱이 같은 키로 서명돼 있어야 한다.
 * - 쉬기는 지금 + [CollectPause.MAX_PAUSE_MS](3시간)까지. 기록이 3시간보다 길면 그 뒤로는 실제 앱 감지가 다시 켜진다.
 *   도구 앱이 갑자기 죽어 다시 켜기를 못 보내도 3시간 뒤에는 실제 앱이 저절로 다시 감지한다.
 * - 실제 앱이 없거나 보내기가 막혀도 기록은 그대로 한다 (logcat에만 남김).
 */
object RealAppPause {
    private const val TAG = "WatchOutCollect"

    /** 기록 시작: 3시간 동안 실제 앱 감지 쉬기 */
    fun pause(context: Context, nowMs: Long = System.currentTimeMillis()) =
        send(context, CollectProtocol.ACTION_PAUSE_DETECTION) {
            putExtra(CollectProtocol.EXTRA_UNTIL_MS, nowMs + CollectPause.MAX_PAUSE_MS)
        }

    /** 기록 끝: 실제 앱 감지 다시 켜기 */
    fun resume(context: Context) = send(context, CollectProtocol.ACTION_RESUME_DETECTION) {}

    private fun send(context: Context, action: String, extras: Intent.() -> Unit) {
        val intent = Intent(action)
            .setComponent(ComponentName(CollectProtocol.PAUSE_PACKAGE, CollectProtocol.PAUSE_RECEIVER))
            .addFlags(Intent.FLAG_INCLUDE_STOPPED_PACKAGES)
            .apply(extras)
        runCatching { context.sendBroadcast(intent) }
            .onSuccess { Log.i(TAG, "실제 앱에 보냄: $action") }
            .onFailure { Log.w(TAG, "실제 앱에 못 보냄 ($action): ${it.message}") }
    }
}
