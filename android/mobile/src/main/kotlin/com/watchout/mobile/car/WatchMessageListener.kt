// 워치가 보낸 것을 받는 서비스 (앱이 닫혀 있어도 구글 플레이 서비스가 깨운다).
// 명령·낙상 의심 → 로봇카(CarConnectionService), 제스처 등록 진행·목록·백업 → CarHub, 채팅·음성 → ChatHub (#71·#113).
package com.watchout.mobile.car

import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import com.watchout.gesture.WatchLink
import com.watchout.mobile.activity.ActivityLog
import com.watchout.mobile.activity.ActivityOrigin
import com.watchout.mobile.chat.ChatHub

/**
 * 워치가 보낸 것을 받는다. 앱 화면이 닫혀 있어도 시스템(구글 플레이 서비스)이 깨워서 알려준다.
 *
 * - 명령·낙상 의심 → 로봇카로 전달 ([CarConnectionService]). 낙상 의심은 서비스가 꺼져 있어도
 *   "로봇카에 연결되지 않아 확인하러 못 가요"를 폰·워치에 알리고 서비스를 다시 켜 본다 (#216)
 * - 제스처 등록 진행 상황, 내 제스처 목록·백업 → [CarHub] (화면이 본다)
 * - 채팅 글·음성 → [ChatHub] (펫 채팅, #113)
 */
class WatchMessageListener : WearableListenerService() {

    // ── 워치 메시지 (한 번 보내는 것) ──

    override fun onMessageReceived(event: MessageEvent) {
        val text = String(event.data, Charsets.UTF_8)
        when (event.path) {
            WatchLink.MSG_CMD -> {
                val result = CarConnectionService.forwardCommand(text)
                val line = WatchCommandLog.describe(text) + result.note
                CarHub.log(line)
                ActivityLog.record(applicationContext, ActivityOrigin.WATCH, line, result == ForwardResult.SENT) // 보호자도 본다 (#302)
                // 폰이 일부러 막았으면 워치에 알려, 이 명령으로 켜거나 끈 빛 신호를 되돌리게 한다 (#300)
                result.watchWhy?.let { why ->
                    WatchLink.cmdBlocked(text, why)?.let { notice ->
                        WatchBridge.sendAsync(applicationContext, WatchLink.MSG_CMD_BLOCKED, notice)
                    }
                }
            }
            // 기록·폰 알림·못 보냈을 때 워치에 돌려주기는 forwardFall이 한다. 서비스가 꺼져 있어도 (#216)
            WatchLink.MSG_FALL -> CarConnectionService.forwardFall(applicationContext, text, fromWatch = true)
            WatchLink.MSG_REG_STATE -> WatchLink.parseRegState(text)?.let { CarHub.reg.value = it }
            WatchLink.MSG_GESTURES_DATA -> CarHub.gestureExport.value = text
            WatchLink.MSG_CHAT -> ChatHub.say(text, fromWatch = true)
            WatchLink.MSG_VOICE -> ChatHub.hear(event.data, fromWatch = true)
            WatchLink.MSG_VOICE_PREVIEW -> ChatHub.transcribeForWatch(event.data)
        }
    }

    // ── 워치 데이터 (마지막 값이 남는 것) ──

    override fun onDataChanged(events: DataEventBuffer) {
        for (e in events) {
            if (e.type != DataEvent.TYPE_CHANGED || e.dataItem.uri.path != WatchLink.PATH_GESTURES) continue
            val text = DataMapItem.fromDataItem(e.dataItem).dataMap.getString(WatchLink.KEY_JSON).orEmpty()
            CarHub.gestures.value = WatchLink.parseGestureList(text)
        }
    }
}
