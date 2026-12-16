// 🛑 강제 정지가 풀리는 명령인지 (#301). 차 노드(car/watchout_car_node.py `_estopped`)와 같은 규칙.
package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json

/**
 * 차 노드는 강제 정지 뒤 사람이 새로 시킬 때까지 팔 이동 부탁·보호자 조종·자동 집 복귀를 받지 않는다.
 * "사람이 새로 시킨 것" = 멈춤이 아니고 출처(`source`)가 팔·보호자가 아닌 명령. 폰은 이 규칙으로
 * 🛑 강제 정지 중 띠([CarHub.estopped])를 내린다. 차가 강제 정지 상태를 직접 알려 주면(#299) 그것으로 바꾼다.
 */
object EstopLatch {
    /** 강제 정지를 풀지 않는 출처 (차 노드 `ESTOP_HELD_SOURCES`와 같음) */
    private val HELD_SOURCES = setOf(CarProtocol.SOURCE_ARM, CarProtocol.SOURCE_GUARDIAN)

    /** 이 명령을 보내면 차가 강제 정지를 푸나 */
    fun releasedBy(commandJson: String): Boolean {
        val m = runCatching { Json.parseFlat(commandJson) }.getOrNull() ?: return false
        val cmd = m["cmd"] as? String ?: return false
        return cmd != "stop" && m["source"] !in HELD_SOURCES
    }
}
