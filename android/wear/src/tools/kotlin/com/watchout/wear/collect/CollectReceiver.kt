// "WatchOut 도구" 앱의 데이터 모으기(#236): PC가 adb로 보내는 방송(시작·표시·끝·상태)을 받는 곳.
// 매니페스트에서 DUMP 권한으로 막아 두어 adb shell(과 시스템)만 보낼 수 있다. 다른 앱은 못 보낸다.
package com.watchout.wear.collect

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.watchout.gesture.CollectKind
import com.watchout.gesture.CollectProtocol
import com.watchout.wear.HandPref

/**
 * PC → 워치 데이터 모으기 명령 받기.
 *
 * ```
 * adb shell am broadcast -n com.watchout.mobile.tools/com.watchout.wear.collect.CollectReceiver \
 *     -a com.watchout.collect.START --es kind daily [--es hand LEFT]
 * adb shell am broadcast ... -a com.watchout.collect.MARK --es text "'소파에 앉음'"
 * adb shell am broadcast ... -a com.watchout.collect.STOP
 * adb shell am broadcast ... -a com.watchout.collect.STATUS
 * ```
 * 모든 명령은 결과 번호(0 잘됨, 1 오류)와 JSON 한 줄([CollectProtocol.statusJson] 또는 `{"error":...}`)로 답한다.
 * `am broadcast`는 이것을 `Broadcast completed: result=0, data="{...}"`로 찍는다.
 */
class CollectReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val (code, json) = handle(context, intent)
        // 답을 기다리는 방송(am broadcast는 순서 방송으로 보낸다)일 때만 답을 넣을 수 있다
        if (isOrderedBroadcast) setResult(code, json, null)
    }

    private fun handle(context: Context, intent: Intent): Pair<Int, String> = when (intent.action) {
        CollectProtocol.ACTION_START -> start(context, intent)
        CollectProtocol.ACTION_MARK -> {
            val text = intent.getStringExtra(CollectProtocol.EXTRA_TEXT)
            when {
                text.isNullOrBlank() -> error("text가 비었어요")
                CollectSession.active == null -> error("기록 중이 아니에요")
                !CollectSession.mark(text) -> error("표시를 못 썼어요")
                else -> ok()
            }
        }
        CollectProtocol.ACTION_STOP -> {
            CollectSession.stop(context)
            ok()
        }
        CollectProtocol.ACTION_STATUS -> ok()
        else -> error("모르는 명령: ${intent.action}")
    }

    private fun start(context: Context, intent: Intent): Pair<Int, String> {
        // 이미 기록 중이면 새로 시작하지 않고 지금 상태만 알려 준다
        if (CollectSession.active != null) return ok()
        val kindText = intent.getStringExtra(CollectProtocol.EXTRA_KIND)
        val kind = CollectKind.fromId(kindText)
            ?: return error("kind는 ${CollectKind.entries.joinToString("|") { it.id }} 중 하나예요 (받은 값: $kindText)")
        val handText = intent.getStringExtra(CollectProtocol.EXTRA_HAND)
        val hand = if (handText == null) {
            HandPref.get(context) // 도구 앱 메뉴에서 정한 찬 손
        } else {
            CollectProtocol.parseHand(handText) ?: return error("hand는 LEFT|RIGHT 중 하나예요 (받은 값: $handText)")
        }
        val failed = CollectSession.start(context, kind, hand)
        return if (failed != null) error(failed) else ok()
    }

    private fun ok() = CollectProtocol.RESULT_OK to CollectProtocol.statusJson(CollectSession.status())

    private fun error(message: String) = CollectProtocol.RESULT_ERROR to CollectProtocol.errorJson(message)
}
