// 폰(💬 채팅·🚗 로봇카 탭 버튼)에서 로봇카로 명령을 보내는 한 길 (#124·#125·#148).
// 보낸 뒤 워치에 빛 신호 알림을 보내고, 받은 워치가 없으면 폰 빛 신호(PhoneBeacon)를 켠다.
package com.watchout.mobile.car

import android.content.Context
import com.watchout.gesture.BeaconBlinker
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.WatchLink
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * **폰에서** 로봇카로 명령을 보내는 한 길 (💬 채팅·음성, 🚗 로봇카 탭 버튼이 함께 쓴다, #124·#125).
 *
 * 로봇카에 보낸 뒤 워치에도 알려서([WatchLink.MSG_BEACON]) "이리 와"면 워치 빛 신호를 켜고,
 * 다른 명령(멈춰 등)이면 끈다. 워치에서 보낸 명령일 때 워치가 스스로 하는 일과 똑같게 만든 것이다.
 * 로봇카가 도착하면 끄는 일(#105)은 지금처럼 로봇카 상태(`car_state`)를 받은 워치가 한다.
 * 알림을 받은 워치가 없으면 폰 화면이 대신 깜빡인다 ([PhoneBeacon], #148).
 *
 * 워치 제스처로 온 명령([WatchMessageListener])은 이 길을 쓰지 않는다. 워치가 이미 빛을 켰는데
 * 폰이 또 알리면 깜빡임이 처음부터 다시 시작돼 "움직였다가 멈추면 끄기"가 꼬일 수 있기 때문이다.
 */
object PhoneCarCommands {
    // 워치에 알리기는 블루투스를 기다리는 일이라 화면·통신 스레드를 막지 않게 따로 돌린다
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** 워치·폰 빛 신호만 끈다 (🛑 강제 정지: 명령은 따로 보냈다) */
    fun stopBeacon(context: Context) {
        val stop = CarProtocol.command(CarCommand.STOP, CarButtons.SOURCE, gesture = null, ts = System.currentTimeMillis())
        WatchLink.beaconNotice(stop, sentToCar = true)?.let { notice ->
            val app = context.applicationContext
            scope.launch {
                val watchGotIt = WatchBridge.send(app, WatchLink.MSG_BEACON, notice)
                PhoneBeacon.shared.onCommandSent(WatchLink.parseBeaconNotice(notice), watchGotIt)
            }
        }
    }

    /**
     * 🐶 물어와처럼 이리 와가 아닌 명령이지만 차가 빛으로 주인을 찾을 때: [json]을 보내고, 보냈으면 이리 와와 같은 빛 신호를 켠다.
     * 빛은 이리 와처럼 로봇카가 움직였다가 서면(주인 앞 도착) 꺼진다.
     */
    fun sendWithBeacon(context: Context, json: String): ForwardResult {
        val result = CarConnectionService.forwardCommand(json)
        if (result != ForwardResult.SENT) return result
        // 로봇카가 이미 주인 앞이면 사람을 다시 찾지 않으니 빛을 켜지 않는다 (#297, 2026-12-16 사용자 결정)
        if (CarHub.link.value.carAtOwner && BeaconBlinker.skippedAtOwner(BeaconBlinker.wireCmdOf(json))) return result
        val call = CarProtocol.command(CarCommand.APPROACH, CarButtons.SOURCE, gesture = null, ts = System.currentTimeMillis())
        WatchLink.beaconNotice(call, sentToCar = true)?.let { notice ->
            val app = context.applicationContext
            scope.launch {
                val watchGotIt = WatchBridge.send(app, WatchLink.MSG_BEACON, notice)
                PhoneBeacon.shared.onCommandSent(WatchLink.parseBeaconNotice(notice), watchGotIt)
            }
        }
        return result
    }

    /** [json] 명령을 로봇카로 보내고 워치 빛 신호를 맞춘다. 결과는 로봇카로 보냈는지 */
    fun send(context: Context, json: String): ForwardResult {
        val result = CarConnectionService.forwardCommand(json)
        // 가져와·물어와는 로봇카가 주인 앞이면 빛을 켜지 않는다 (#297)
        WatchLink.beaconNotice(json, sentToCar = result == ForwardResult.SENT, carAtOwner = CarHub.link.value.carAtOwner)?.let { notice ->
            val app = context.applicationContext
            scope.launch {
                // 워치가 받았으면 워치가 깜빡인다. 받은 워치가 없으면 폰 화면이 대신 깜빡인다 (#148)
                val watchGotIt = WatchBridge.send(app, WatchLink.MSG_BEACON, notice)
                PhoneBeacon.shared.onCommandSent(WatchLink.parseBeaconNotice(notice), watchGotIt)
            }
        }
        return result
    }
}
