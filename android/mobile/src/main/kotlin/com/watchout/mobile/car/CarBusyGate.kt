// 로봇카가 일하는 중이면 새 명령을 보내지 않는다 (2026-12-15 사용자 결정, #300).
// 가져오기 도중 "이리 와"가 들어와 가져오기를 끊고 가 버렸다 → 폰이 막는다 (폰·워치·채팅·음성 명령은 모두 폰을 거친다).
package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json

/** [CarBusyGate]가 명령을 막은 까닭 */
enum class BusyBlock {
    /** 로봇카가 일하는 상태(`moving`·`checking`·`show` 등)를 알려 왔다 */
    CAR_BUSY,

    /** 🐶 물어와를 보낸 뒤 아직 끝나지 않았다 (물어와 동안 차 노드는 `idle`이라 상태만 보면 모른다) */
    FETCH,

    /** 같은 명령을 [CarBusyGate.REPEAT_MS] 안에 방금 보냈다 (제스처가 두 번 잡힘 등) */
    REPEAT,
}

/**
 * 지금 새 명령을 막을지 정한다.
 *
 * 1. **일하는 중** ([BusyBlock.CAR_BUSY]): 로봇카가 마지막으로 알려 준 상태(`status`의 `state`)가
 *    [CarProtocol.isCarFree]가 아니고 받은 지 [STALE_MS] 안.
 * 2. **물어와 중** ([BusyBlock.FETCH], #300): 물어와(`grab`)는 차 쪽 도구가 하고 차 노드는 `grab`을 거절하며 `idle`을 보낸다.
 *    그래서 상태만 보면 한가해 보여 잘못 잡힌 "이리 와"가 그대로 가 물어와를 끊었다(2026-12-15 실물).
 *    폰이 물어와를 보낸 때부터 아래 중 하나까지 일하는 중으로 본다.
 *    - 멈춤(✋·🛑)을 보냄
 *    - 로봇카가 그 물어와 명령의 `id`로 한가한 답(`idle` "인형 물어왔어요"·거절 등)을 보냄 (#325: 전에는 끝난 뒤에도
 *      [FETCH_QUIET_MS] 동안 🏠 집으로가 막혔다). 폰이 보낼 때 [tagFetch]로 `id`를 붙인다
 *    - 로봇카가 한 번이라도 움직인 뒤 [FETCH_QUIET_MS] 동안 계속 서 있음 (잡는 동안 약 27초 서 있어서 그보다 길게)
 *    - 보낸 지 [FETCH_MAX_MS] (끝을 놓쳐도 영영 막히지 않게)
 * 3. **같은 명령 되풀이** ([BusyBlock.REPEAT], #300): 출처·시각·id를 뺀 내용이 같은 명령을 [REPEAT_MS] 안에 또 보내려 하면 버린다.
 *    잘못 잡힌 제스처가 "이리 와"를 여러 번 보내 차가 처음부터 다시 둘러봤다.
 *
 * 그래도 보내는 것:
 * - 멈춤(`stop`, 🛑 강제 정지 포함): 멈추라는 말은 늘 먼저. 되풀이도 거르지 않는다
 * - 조이스틱 `drive`: 조종하는 동안 차가 `moving`이라 막으면 조종이 안 된다. 150ms마다 같은 값이 가니 되풀이도 거르지 않는다
 * - "팔 접고 집으로"(`go_home` + `fold_arm`): 낙상 화면·보호자 상황 종료. 차가 낙상 확인 중이면 차가 거절하고
 *   `GoHomeAfterCheck`가 끝난 뒤 다시 보낸다
 * - 낙상 의심(`fall` 토픽)은 명령 줄이 아니라 이 문을 지나지 않는다 (낙상은 늘 간다)
 *
 * 상태를 모르면(연결 직후·끊김 뒤) 1은 막지 않는다. 물어와는 차가 계속 하므로 연결이 바뀌어도 잊지 않는다.
 */
class CarBusyGate(private val clock: () -> Long = System::currentTimeMillis) {
    private var state: String? = null
    private var at = 0L

    // 물어와 (#300)
    private var fetchAt: Long? = null
    private var fetchSawWork = false
    private var fetchFreeSince: Long? = null
    private var fetchId: String? = null
    private var fetchSeq = 0

    // 되풀이 거르기 (#300)
    private var lastKey: Map<String, Any?>? = null
    private var lastAt = 0L

    /**
     * 물어와(`grab`) 명령에 `id`가 없으면 붙인다 (#325). 차는 물어와가 끝나거나 거절할 때 같은 `id`로 답한다(#122).
     * 다른 명령은 그대로 돌려준다
     */
    @Synchronized
    fun tagFetch(commandJson: String): String {
        val m = parse(commandJson) ?: return commandJson
        if (m["cmd"] != FETCH_CMD || m["id"] != null) return commandJson
        fetchSeq += 1
        return Json.obj(LinkedHashMap(m).apply { put("id", "fetch-${clock()}-$fetchSeq") })
    }

    /** 로봇카 `status`를 받았다. [statusId]는 답의 `id` (없으면 null) */
    @Synchronized
    fun onCarState(carState: String?, statusId: String? = null) {
        state = carState
        at = clock()
        if (fetchAt == null || carState == null) return
        // 그 물어와 명령의 한가한 답 = 물어와가 끝났거나 차가 거절했다 (#325)
        if (statusId != null && statusId == fetchId && CarProtocol.isCarFree(carState)) {
            fetchAt = null
            fetchId = null
            return
        }
        if (!CarProtocol.isCarFree(carState)) {
            fetchSawWork = true
            fetchFreeSince = null
        } else if (fetchSawWork && fetchFreeSince == null) {
            fetchFreeSince = at
        }
    }

    /** 연결·끊김: 지난 로봇카 상태를 잊는다 (물어와는 차가 계속 하니 그대로) */
    @Synchronized
    fun reset() {
        state = null
    }

    /** 명령을 로봇카로 보냈다. 물어와 시작·끝과 되풀이 거르기에 쓴다 */
    @Synchronized
    fun onSent(commandJson: String) {
        val m = parse(commandJson) ?: return
        when (m["cmd"]) {
            "stop" -> {
                fetchAt = null
                lastKey = null
            }
            "drive" -> Unit
            else -> {
                if (m["cmd"] == FETCH_CMD) {
                    fetchId = m["id"] as? String
                    fetchAt = clock()
                    fetchSawWork = false
                    fetchFreeSince = null
                }
                lastKey = keyOf(m)
                lastAt = clock()
            }
        }
    }

    /** 지금 로봇카가 일하는 중인가 (상태로) */
    @Synchronized
    fun busy(): Boolean {
        val s = state ?: return false
        return !CarProtocol.isCarFree(s) && clock() - at <= STALE_MS
    }

    /** 물어와를 보낸 뒤 아직 안 끝났나 */
    @Synchronized
    fun fetching(): Boolean {
        val start = fetchAt ?: return false
        val now = clock()
        val quietDone = fetchFreeSince?.let { now - it >= FETCH_QUIET_MS } == true
        if (now - start > FETCH_MAX_MS || quietDone) {
            fetchAt = null
            return false
        }
        return true
    }

    /** 이 명령을 막을까. 막으면 까닭, 보내면 null */
    @Synchronized
    fun check(commandJson: String): BusyBlock? {
        val m = parse(commandJson)
        val cmd = m?.get("cmd")
        if (cmd == "stop" || cmd == "drive") return null
        if (cmd == "go_home" && m?.get("fold_arm") == true) return null
        if (busy()) return BusyBlock.CAR_BUSY
        if (fetching()) return BusyBlock.FETCH
        if (m != null && keyOf(m) == lastKey && clock() - lastAt <= REPEAT_MS) return BusyBlock.REPEAT
        return null
    }

    /** 이 명령을 보내지 않고 막을까 */
    fun blocks(commandJson: String): Boolean = check(commandJson) != null

    private fun parse(json: String): Map<String, Any?>? = runCatching { Json.parseFlat(json) }.getOrNull()

    /** 같은 명령인지 볼 내용: 덧붙이는 정보(출처·제스처·시각·id)를 뺀 나머지 */
    private fun keyOf(m: Map<String, Any?>): Map<String, Any?> = m.filterKeys { it !in EXTRA_FIELDS }

    companion object {
        /** 이만큼 아무 상태도 안 오면 일하는 중이라고 믿지 않는다 (가장 긴 일: 낙상 확인 180초·물건 찾기 120초) */
        const val STALE_MS = 5 * 60_000L

        /** 물어와를 보낸 뒤 이만큼 지나면 끝났다고 본다 (끝 신호를 놓쳐도 영영 막히지 않게) */
        const val FETCH_MAX_MS = 3 * 60_000L

        /** 물어와 중 로봇카가 움직인 뒤 이만큼 계속 서 있으면 끝났다고 본다 (팔이 잡는 동안 약 27초 서 있음) */
        const val FETCH_QUIET_MS = 40_000L

        /** 같은 명령을 이만큼 안에 또 보내면 버린다 */
        const val REPEAT_MS = 5_000L

        /** 물어와(가져오기): 차 쪽 도구는 모든 `grab`을 물어와로 받는다 (#299) */
        private const val FETCH_CMD = "grab"

        private val EXTRA_FIELDS = setOf("source", "gesture", "ts", "id")
    }
}
