// 로봇카가 일하는 중이면 새 명령을 보내지 않는다 (2026-12-15 사용자 결정).
// 가져오기 도중 "이리 와"가 들어와 가져오기를 끊고 가 버렸다 → 폰이 막는다 (폰·워치·채팅·음성 명령은 모두 폰을 거친다).
package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json

/**
 * 로봇카가 마지막으로 알려 준 상태(`status`의 `state`)로 지금 새 명령을 막을지 정한다.
 *
 * - 일하는 중 = [CarProtocol.isCarFree]가 아닌 상태(`moving`·`checking`·`show` 등)를 받은 지 [STALE_MS] 안
 * - 그래도 보내는 것:
 *   - 멈춤(`stop`, 🛑 강제 정지 포함): 멈추라는 말은 늘 먼저 (어떻게 할지는 나중에 정함, 2026-12-15 사용자: 일단 둠)
 *   - 조이스틱 `drive`: 조종하는 동안 차가 `moving`이라 막으면 조종이 안 된다
 *   - "팔 접고 집으로"(`go_home` + `fold_arm`): 낙상 화면·보호자 상황 종료. 차가 낙상 확인 중이면 차가 거절하고
 *     `GoHomeAfterCheck`가 끝난 뒤 다시 보낸다
 * - 낙상 의심(`fall` 토픽)은 명령 줄이 아니라 이 문을 지나지 않는다 (낙상은 늘 간다)
 * - 상태를 모르면(연결 직후·끊김 뒤) 막지 않는다. 마지막 상태가 [STALE_MS]보다 오래됐어도 막지 않는다
 *   (차가 끝났다는 답을 놓쳐 영영 못 보내게 되지 않게)
 */
class CarBusyGate(private val clock: () -> Long = System::currentTimeMillis) {
    private var state: String? = null
    private var at = 0L

    /** 로봇카 `status`를 받았다 */
    @Synchronized
    fun onCarState(carState: String?) {
        state = carState
        at = clock()
    }

    /** 연결·끊김: 지난 상태를 잊는다 */
    @Synchronized
    fun reset() {
        state = null
    }

    /** 지금 로봇카가 일하는 중인가 */
    @Synchronized
    fun busy(): Boolean {
        val s = state ?: return false
        return !CarProtocol.isCarFree(s) && clock() - at <= STALE_MS
    }

    /** 이 명령을 보내지 않고 막을까 */
    fun blocks(commandJson: String): Boolean {
        if (!busy()) return false
        val m = runCatching { Json.parseFlat(commandJson) }.getOrNull() ?: return true
        return when (m["cmd"]) {
            "stop", "drive" -> false
            "go_home" -> m["fold_arm"] != true
            else -> true
        }
    }

    companion object {
        /** 이만큼 아무 상태도 안 오면 일하는 중이라고 믿지 않는다 (가장 긴 일: 낙상 확인 180초·물건 찾기 120초) */
        const val STALE_MS = 5 * 60_000L

        const val BLOCKED_LOG = "⏳ 로봇카가 하던 일이 있어 새 명령은 보내지 않았어요 (멈춤만 받아요)"
    }
}
