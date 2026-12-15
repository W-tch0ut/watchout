// 워치가 보낸 것을 받는 서비스 (앱이 닫혀 있어도 구글 플레이 서비스가 깨운다).
// 명령·낙상 의심 → 로봇카(CarConnectionService), 제스처 등록 진행·목록·백업 → CarHub, 채팅·음성 → ChatHub (#71·#113).
package com.watchout.mobile.car

import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import com.watchout.command.RobotCommand
import com.watchout.command.fromWire
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json
import com.watchout.gesture.WatchLink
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
                val note = when (CarConnectionService.forwardCommand(text)) {
                    ForwardResult.SENT -> ""
                    ForwardResult.NOT_CONNECTED -> " (로봇카 연결 안 됨)"
                    ForwardResult.BUSY -> " (로봇카가 하던 일이 있어 보러 가지 않음)"
                    ForwardResult.CAR_BUSY -> " (로봇카가 하던 일이 있어 보내지 않음)"
                    ForwardResult.FALL_ALARM -> " (낙상 화면 중이라 보내지 않음: 상황 종료·직접 신고로 끝내 주세요)"
                }
                CarHub.log(describeCommand(text) + note)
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

    // ── 내부 도움 함수 ──

    /** "✋ 부르기 → 이리 와 (다가오기)" 처럼 기록할 한 줄 */
    private fun describeCommand(json: String): String {
        val m = runCatching { Json.parseFlat(json) }.getOrNull() ?: return "명령"
        val gesture = m["gesture"] as? String
        // 명령 표현은 RobotCommand 하나 (#215). 이름표가 있으면 그 이름, 없으면(뒤로 180° 등) 짧은 이름
        val robot = RobotCommand.fromWire(m)
        val label = when {
            CarProtocol.isFetchGame(json) -> CarButtons.FETCH_GAME.title // 워치 🐶 물어와 (리모컨 가져오기와 같은 grab)
            robot != null -> CarCommand.of(robot)?.label ?: robot.label
            else -> m["cmd"] as? String ?: "?"
        }
        return when {
            gesture != null -> "✋ $gesture → $label"
            m["source"] == CarProtocol.SOURCE_VOICE -> "🎤 $label" // 워치 음성 명령 (#71)
            else -> "▶ $label"
        }
    }
}
