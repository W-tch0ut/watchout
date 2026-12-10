// 실제 워치 앱이 도구 앱(#236 데이터 모으기)의 "감지 쉬기·다시 켜기" 방송을 받는 곳.
// 매니페스트(src/app)에서 COLLECT_PAUSE 권한(signature)으로 막아, 같은 키로 서명한 도구 앱만 보낼 수 있다.
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.watchout.gesture.CollectProtocol

/**
 * 도구 앱 → 실제 앱: 데이터를 모으는 동안 제스처·낙상 감지 쉬기 (#236).
 *
 * - [CollectProtocol.ACTION_PAUSE_DETECTION] + [CollectProtocol.EXTRA_UNTIL_MS]: 그때까지 쉰다 (최대 3시간)
 * - [CollectProtocol.ACTION_RESUME_DETECTION]: 바로 다시 감지
 *
 * 실제 앱 매니페스트(src/app)에만 등록한다. 도구 앱에는 이 클래스가 들어가도 등록하지 않아 받지 않는다.
 */
class CollectPauseReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            CollectProtocol.ACTION_PAUSE_DETECTION -> {
                val until = intent.getLongExtra(CollectProtocol.EXTRA_UNTIL_MS, 0L)
                Log.i(TAG, "데이터 모으기 시작 → 감지 쉬기")
                CollectPauseStore.pause(context, until)
            }
            CollectProtocol.ACTION_RESUME_DETECTION -> {
                Log.i(TAG, "데이터 모으기 끝 → 감지 다시 켜기")
                CollectPauseStore.resume(context)
            }
        }
    }

    private companion object {
        const val TAG = "WatchOutCollect"
    }
}
