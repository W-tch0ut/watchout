// 음성 명령(RobotCommand)을 source:"voice"를 붙여 폰으로 보낸다 → 폰이 로봇카에 전달 (#42, #69).
// 실제 보내기·화면 기록·빛 신호는 demo.PhoneCommands가 제스처 명령과 같은 길로 한다.
package com.watchout.wear.voice

import android.content.Context
import android.util.Log
import com.watchout.command.CommandSender
import com.watchout.command.RobotCommand
import com.watchout.gesture.BeaconBlinker
import com.watchout.gesture.CarProtocol
import com.watchout.wear.demo.PhoneCommands

/**
 * 음성 명령을 폰으로 보낸다 → 폰이 로봇카에 전달한다 (제스처 명령과 같은 길, #42).
 *
 * 메시지는 [RobotCommand.toJson] 그대로에 `source:"voice"`와 시각만 덧붙인다
 * (로봇카는 모르는 필드를 무시하고, 폰·로봇카 기록에서 어디서 온 명령인지 구분할 수 있다).
 * 받아쓴 말(사용자가 한 말)은 보내지 않는다. 명령만 나간다.
 *
 * Logcat에서 보기: `adb logcat -s WatchOutCmd`
 */
class PhoneCommandSender(context: Context) : CommandSender {
    private val app = context.applicationContext

    override fun send(command: RobotCommand) {
        val json = CarProtocol.withSource(command.toJson(), "voice", System.currentTimeMillis())
        Log.i(TAG, json)
        // 음성으로 "이리 와"를 해도 제스처와 똑같이 빛 신호를 켠다 (#102)
        PhoneCommands.send(app, json, BeaconBlinker.wireCmdOf(json), "🎤 ${command.toJson()}")
    }

    companion object {
        const val TAG = "WatchOutCmd"
    }
}
