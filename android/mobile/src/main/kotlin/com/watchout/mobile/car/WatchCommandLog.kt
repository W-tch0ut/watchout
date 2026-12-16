// 워치에서 온 명령(MSG_CMD)을 폰 🚗 최근 일에 남길 한 줄로 바꾼다 (#295).
// 안드로이드에 의존하지 않아 JUnit으로 시험한다.
package com.watchout.mobile.car

import com.watchout.command.RobotCommand
import com.watchout.command.fromWire
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json

/**
 * 워치 명령 기록 한 줄. 폰 버튼은 "📱 …"으로 남는데 워치 쪽은 기호(✋·🎤·▶)만 있어서 어디서 보냈는지 헷갈렸다
 * (2026-12-15 사용자). 그래서 늘 "⌚ 워치"로 시작하고 손짓·음성·버튼을 말로 붙인다.
 * 이 줄은 보호자 상태 답장의 "최근 기록"에도 그대로 실린다.
 */
object WatchCommandLog {
    /**
     * 예) "⌚ 워치 손짓 '부르기' → 이리 와 (다가오기)", "⌚ 워치 음성 → 멈춰", "⌚ 워치 버튼 → 🐶 물어와".
     * JSON을 못 읽으면 "⌚ 워치 명령"
     */
    fun describe(json: String): String {
        val m = runCatching { Json.parseFlat(json) }.getOrNull() ?: return "$PREFIX 명령"
        val gesture = m["gesture"] as? String
        val label = labelOf(m, json)
        return when {
            gesture != null -> "$PREFIX 손짓 '$gesture' → $label"
            m["source"] == CarProtocol.SOURCE_VOICE -> "$PREFIX 음성 → $label" // 워치 음성 명령 (#71)
            m["source"] == CarButtons.SOURCE -> "$PREFIX 버튼 → $label"
            else -> "$PREFIX → $label"
        }
    }

    /** 명령 JSON의 이름표만 (예: "이리 와 (다가오기)", "🐶 물어와"). 못 읽으면 "명령" (#302: 채팅 기록에도 씀) */
    fun labelOf(json: String): String {
        val m = runCatching { Json.parseFlat(json) }.getOrNull() ?: return "명령"
        return labelOf(m, json)
    }

    private fun labelOf(m: Map<String, Any?>, json: String): String {
        // 명령 표현은 RobotCommand 하나 (#215). 이름표가 있으면 그 이름, 없으면(뒤로 180° 등) 짧은 이름
        val robot = RobotCommand.fromWire(m)
        return when {
            CarProtocol.isFetchGame(json) -> CarButtons.FETCH_GAME.title // 워치 🐶 물어와 (리모컨 가져오기와 같은 grab)
            robot != null -> CarCommand.of(robot)?.label ?: robot.label
            else -> m["cmd"] as? String ?: "?"
        }
    }

    private const val PREFIX = "⌚ 워치"
}
