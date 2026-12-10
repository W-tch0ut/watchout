// 로봇카 명령을 폰으로 보내는 한 길 (제스처·버튼·음성 공용, #42).
// 보내기 → 화면 기록 → 빛 신호 켜기/끄기(#102)를 늘 같은 순서로 한다.
package com.watchout.wear.core

import android.content.Context
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.WatchLink

/**
 * 로봇카 명령을 폰에 보내는 한 길 (제스처·버튼·음성이 함께 쓴다). 폰이 로봇카에 전달한다.
 * 보내기 → 화면 기록 → 빛 신호(#102) 켜기/끄기를 늘 같은 순서로 한다.
 */
object PhoneCommands {

    /** 제스처·버튼 명령 */
    fun send(context: Context, cmd: CarCommand, source: String, gesture: String?) {
        send(
            context,
            json = CarProtocol.command(cmd, source, gesture, System.currentTimeMillis()),
            wireCmd = cmd.wireCmd,
            logLine = if (gesture != null) "✋ $gesture → ${cmd.label}" else "▶ ${cmd.label}",
        )
    }

    /**
     * 이미 만든 명령 JSON을 보낸다.
     * @param wireCmd 빛 신호를 켤지 끌지 정할 명령 이름 (`approach` 등)
     * @param logLine 화면 기록 한 줄. 메인 스레드가 아니면 메인으로 넘겨 남긴다
     */
    fun send(context: Context, json: String, wireCmd: String?, logLine: String) {
        PhoneLink.sendToPhone(context, WatchLink.MSG_CMD, json)
        if (isMainThread()) WatchState.log(logLine) else onMain { WatchState.log(logLine) }
        // "이리 와"면 화면을 깜빡여 로봇카가 나를 찾게 하고, 다른 명령이면 깜빡임을 끈다 (#102).
        // 로봇카에 연결돼 있지 않으면 명령은 보내되(폰이 전달할 수도 있다) 빛은 켜지 않는다 (#242)
        Beacon.onWatchCommand(context, wireCmd)
    }
}
