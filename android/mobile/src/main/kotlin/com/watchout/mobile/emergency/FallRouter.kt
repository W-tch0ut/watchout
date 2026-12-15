// 낙상 의심·결과의 길잡이 (#216): 로봇카로 보낼지·기다릴지, 폰 알림·기록 문구, 워치에 돌려줄 결과를 정한다.
// 안드로이드 없이 정하기만 하고, 실제로 보내고 띄우는 일은 CarConnectionService가 한다 (PC에서 시험).
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
import com.watchout.gesture.FallSuspected
import com.watchout.gesture.Json
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.mobile.car.CheckInQueue
import com.watchout.mobile.car.ForwardResult

/** 폰에 띄울 알림 한 장 */
data class PhoneAlert(val title: String, val text: String)

/**
 * 낙상 의심 하나를 어떻게 했는지와 그 뒤 할 일.
 * @property log 🚗 탭 "최근 일"에 남길 한 줄
 * @property alert 폰 알림 (없으면 null: 보러 오기는 조용히)
 * @property watchReply 워치에 [com.watchout.gesture.WatchLink.MSG_FALL_RESULT]로 돌려줄 JSON (없으면 null)
 * @property unchecked 로봇카로 못 보내 보호자에게 "확인 못 한 낙상 의심"으로 알릴 것 (#224). 부르는 쪽이
 *   [FallRouter.notifyUnchecked]로 알린다 (인터넷·문자가 걸려 여기서 바로 하지 않는다)
 */
data class FallRoute(
    val result: ForwardResult,
    val log: String,
    val alert: PhoneAlert? = null,
    val watchReply: String? = null,
    val unchecked: FallSuspected? = null,
)

/**
 * 로봇카 결과 하나를 처리한 뒤 할 일.
 * @property outcome 보호자에게 알린 결과 (확정일 때만). 출동 영상 토큰을 차에 넘길 때 알림 id를 쓴다 (#200)
 * @property alertId 보호자에게 보낸 알림 id (확정·확인 못 한 의심 둘 다, 저장했을 때만). 🆘 낙상 화면의
 *   [상황 종료]·[직접 신고]를 이 알림에 남긴다 (#275)
 */
data class ResultRoute(
    val log: String,
    val alert: PhoneAlert? = null,
    val watchReply: String? = null,
    val outcome: RobotFallOutcome.Notified? = null,
    val alertId: String? = null,
)

/**
 * 낙상 의심·결과의 길잡이 (#216). 전에는 [com.watchout.mobile.car.CarConnectionService] 안에 있어 시험할 수 없었다.
 *
 * - **낙상 의심**([forward]): "보러 오기"(source check)는 로봇카가 바쁘면 [CheckInQueue]에 2분까지 들고 있는다 (#141).
 *   진짜 낙상 의심은 바로 보낸다. 폰 알림은 **보낸 결과를 본 뒤** 정한다: 못 보냈으면 "로봇카가 확인하러 가요"라고
 *   하지 않고 "연결되지 않아 확인하러 못 가요"라고 알리고, 워치에도 `delivered:false` 결과를 돌려준다.
 * - **로봇카 상태**([onCarState]): 한가해지면 기다리던 보러 오기를 보낸다.
 * - **로봇카 결과**([onResult]): [RobotFallHandler]가 보호자에게 알리고, 여기서는 폰 알림·기록·워치 문구를 정한다.
 *
 * 앱에 하나만 있다 (AppContainer). 서비스가 꺼져 있어도 워치 리스너가 이것으로 "못 보냈어요"를 알린다.
 * 실제로 보내는 길은 부를 때 `transport`로 넣는다 (보냈으면 true). 여러 스레드에서 불러도 된다.
 *
 * @param clock 지금 시각 (시험에서 바꿔 끼운다)
 */
class FallRouter(
    private val handler: RobotFallHandler,
    private val checkIns: CheckInQueue = CheckInQueue(),
    private val clock: () -> Long = System::currentTimeMillis,
) {
    /** 로봇카가 마지막으로 알려준 상태(state). 모르면 null = 한가하다고 본다 */
    @Volatile
    private var carState: String? = null

    // ── 낙상 의심 (워치·폰 → 로봇카) ──

    /**
     * 낙상 의심 [json]을 로봇카로 보낸다 (또는 보러 오기를 기다리게 한다).
     * @param fromWatch 워치가 보낸 것인가. 워치가 보낸 진짜 낙상 의심을 못 보냈을 때만 워치에 결과를 돌려준다
     *   (폰 시험 버튼으로 보낸 것에 워치가 "못 갔어요"를 띄우면 헷갈린다)
     * @param transport 로봇카로 보내는 길. 보냈으면 true (서비스가 꺼져 있으면 늘 false)
     */
    fun forward(json: String, fromWatch: Boolean, transport: (String) -> Boolean): FallRoute {
        if (CarProtocol.isCheckIn(json)) return forwardCheckIn(json, transport)
        val suspected = CarProtocol.parseFallSuspected(json)
        val why = when (suspected?.source) {
            SamsungFallWatcher.SOURCE -> "갤럭시 워치 낙상 감지에 30초간 응답이 없어요."
            SOURCE_PHONE_TEST -> "폰에서 낙상 테스트를 보냈어요."
            else -> "워치가 충격을 감지했고 10초간 응답이 없어요."
        }
        if (send(json, transport)) {
            return FallRoute(
                result = ForwardResult.SENT,
                log = "🆘 낙상 의심 → 로봇카 확인 요청",
                alert = PhoneAlert(FALL_TITLE, "$why 로봇카가 확인하러 가요"),
            )
        }
        // 로봇카가 못 가면 아무도 모르게 된다 → 진짜 낙상 의심이면 보호자에게도 알린다 (#224, 2026-12-09 사용자 결정)
        val unchecked = suspected?.takeIf { RobotFallHandler.shouldNotifyUnchecked(it.source) }
        return FallRoute(
            result = ForwardResult.NOT_CONNECTED,
            log = "🆘 낙상 의심 (로봇카 연결 안 됨 · 확인하러 못 감)",
            alert = PhoneAlert(NOT_DELIVERED_TITLE, "$why $NOT_DELIVERED" + if (unchecked != null) ". $NOTIFYING" else ""),
            watchReply = if (fromWatch) notDeliveredForWatch(suspected) else null,
            unchecked = unchecked,
        )
    }

    /**
     * 로봇카가 확인하지 못한 낙상 의심을 보호자에게 알린다 (#224). [forward]가 [FallRoute.unchecked]를 줬을 때 부른다.
     * @return 알린 뒤 폰 알림을 바꿀 내용 (같은 알림 자리에 덮어쓴다)
     */
    suspend fun notifyUnchecked(suspected: FallSuspected): ResultRoute {
        val outcome = handler.onNotDelivered(suspected)
        val (title, text) = when (outcome) {
            RobotFallOutcome.NotSignedIn -> NOT_DELIVERED_TITLE to
                "$NOT_DELIVERED. 로그인하지 않아 보호자에게도 알리지 못했어요. 앱에서 로그인해 주세요"
            is RobotFallOutcome.Notified -> UNCHECKED_NOTIFIED_TITLE to "$NOT_DELIVERED. ${describe(outcome)}"
            RobotFallOutcome.AlreadyNotified -> UNCHECKED_NOTIFIED_TITLE to "$NOT_DELIVERED. $ALREADY_NOTIFIED"
            else -> NOT_DELIVERED_TITLE to NOT_DELIVERED // 위 셋 말고는 나오지 않는다
        }
        return ResultRoute("📨 $title", PhoneAlert(title, text), alertId = (outcome as? RobotFallOutcome.Notified)?.alertId)
    }

    /** 보러 오기: 로봇카가 바쁘면 기다리게 하고, 아니면 보낸다. 폰 알림·워치 결과는 없다 (조용히, #45) */
    private fun forwardCheckIn(json: String, transport: (String) -> Boolean): FallRoute {
        if (!CarProtocol.isCarFree(carState)) {
            checkIns.hold(json, clock())
            return FallRoute(ForwardResult.BUSY, "$CHECK_IN_HEAD (로봇카가 하던 일을 마치면 갈게요, 2분까지 기다림)")
        }
        return if (send(json, transport)) {
            FallRoute(ForwardResult.SENT, "$CHECK_IN_HEAD → 로봇카 확인 요청")
        } else {
            FallRoute(ForwardResult.NOT_CONNECTED, "$CHECK_IN_HEAD (로봇카 연결 안 됨)")
        }
    }

    /** 보내기 전에 기억해 둔다 → 이 낙상 의심과 맞는 로봇카 결과만 받는다 ([RobotFallHandler]) */
    private fun send(json: String, transport: (String) -> Boolean): Boolean {
        handler.onFallForwarded(json)
        return transport(json)
    }

    // ── 로봇카 상태 · 기다리던 보러 오기 ──

    /**
     * 로봇카가 상태를 알려줬다. 한가해졌고 기다리던 보러 오기가 있으면 지금 보낸다.
     * @return 기록에 남길 한 줄 (보낸 것이 없으면 null)
     */
    fun onCarState(state: String?, transport: (String) -> Boolean): String? {
        carState = state
        val json = checkIns.onCarState(state, clock()) ?: return null
        return if (send(json, transport)) "🐶 로봇카가 일을 마쳐서 이제 보러 가요" else "🐶 보러 오기를 보내지 못했어요 (로봇카 연결 안 됨)"
    }

    /** 로봇카 연결을 끊었다: 상태를 모르게 된다 (다음 보러 오기는 기다리지 않고 바로 보내 본다) */
    fun onCarGone() {
        carState = null
    }

    /** 기다리던 보러 오기가 [checkInWaitMs] 지나 버려졌으면 기록할 한 줄 (한 번만) */
    fun expireCheckIn(): String? =
        if (checkIns.expire(clock())) "🐶 로봇카가 2분 동안 바빠서 보러 가지 않았어요" else null

    /** 보러 오기를 기다리는 시간. 부르는 쪽이 이만큼 뒤 [expireCheckIn]을 부른다 */
    val checkInWaitMs: Long get() = checkIns.waitMs

    // ── 로봇카 결과 (로봇카 → 폰 → 보호자·워치) ──

    /**
     * 로봇카의 낙상 확인 결과를 처리한다. 확정이면 [RobotFallHandler]가 보호자에게 알린다.
     * 로봇카가 카메라로 판단하지 못했으면(`checked:false`, #257) "확인 못 한 낙상 의심"으로 알리고,
     * 워치에는 "낙상 아님"이 아니라 실패(`delivered:false`)로 돌려준다.
     */
    suspend fun onResult(result: FallResult): ResultRoute {
        val checkIn = handler.pendingSource(result.ts) == CarProtocol.SOURCE_CHECK
        val outcome = handler.onResult(result)
        if (checkIn && outcome == RobotFallOutcome.NotConfirmed) {
            // "쿵!" 보러 왔는데 괜찮았다 → 알림 없이 기록만 (#45)
            return ResultRoute(CHECK_OK, watchReply = forWatch(result, CHECK_OK))
        }
        if (checkIn && outcome == RobotFallOutcome.NotChecked) {
            // "쿵!" 보러 왔는데 판단하지 못했다 → 보러 오기는 조용히 (#45). 워치는 기록만 한다
            return ResultRoute(CHECK_UNJUDGED, watchReply = unjudgedForWatch(result, CHECK_UNJUDGED))
        }
        val unjudged = !result.checked
        val (title, text) = when (outcome) {
            // 가짜·지난 결과는 워치에도 알리지 않는다
            is RobotFallOutcome.Ignored -> return ResultRoute("⚠ ${outcome.reason.message}")
            RobotFallOutcome.NotConfirmed -> "쓰러진 모습이 보이지 않았어요" to "보호자에게 알리지 않았어요"
            RobotFallOutcome.NotChecked -> UNJUDGED_TITLE to "${result.message.ifEmpty { UNJUDGED }}. 보호자에게 알리지 않았어요"
            RobotFallOutcome.AlreadyNotified -> UNJUDGED_NOTIFIED_TITLE to ALREADY_NOTIFIED
            RobotFallOutcome.NotSignedIn -> (if (unjudged) UNJUDGED_TITLE else "쓰러짐 확인 — 로그인이 필요해요") to
                "로그인하지 않아 보호자에게 알리지 못했어요. 앱에서 로그인해 주세요"
            is RobotFallOutcome.Notified -> when {
                !outcome.confirmed -> UNJUDGED_NOTIFIED_TITLE to "${result.message.ifEmpty { UNJUDGED }}. ${describe(outcome)}"
                outcome.test -> "쓰러짐 확인(테스트) → 보호자에게 [테스트]로 알렸어요" to describe(outcome)
                else -> "쓰러짐 확인 → 보호자에게 알렸어요" to describe(outcome)
            }
        }
        return ResultRoute(
            "📨 $title",
            PhoneAlert(title, text),
            if (unjudged) unjudgedForWatch(result, title) else forWatch(result, title),
            // 출동 영상 토큰은 쓰러짐이 확정됐을 때만 차에 넘긴다 (#200, CLAUDE.md 영상 보호)
            outcome = (outcome as? RobotFallOutcome.Notified)?.takeIf { it.confirmed },
            alertId = (outcome as? RobotFallOutcome.Notified)?.alertId,
        )
    }

    companion object {
        /** 폰 시험 버튼으로 보낸 낙상 의심의 source ([com.watchout.mobile.car.ServiceCarSession.testFall]) */
        const val SOURCE_PHONE_TEST = CarProtocol.SOURCE_PHONE_TEST

        const val FALL_TITLE = "⚠ 낙상 의심"
        const val NOT_DELIVERED_TITLE = "⚠ 낙상 의심 — 로봇카가 못 가요"

        /** 로봇카가 못 가서 보호자에게 대신 알렸을 때 (#224) */
        const val UNCHECKED_NOTIFIED_TITLE = "⚠ 낙상 의심 — 보호자에게 알렸어요"

        /** 보호자에게 알리기 시작했을 때 붙이는 말 (#224) */
        const val NOTIFYING = "보호자에게 알리는 중이에요"

        /** 낙상 의심을 로봇카로 보내지 못했을 때 폰·워치에 보이는 말 (#216) */
        const val NOT_DELIVERED = "로봇카에 연결되지 않아 확인하러 못 가요"

        /** 로봇카가 갔지만 카메라로 판단하지 못했을 때 (#257) */
        const val UNJUDGED = "로봇카가 카메라로 판단하지 못했어요"
        const val UNJUDGED_TITLE = "⚠ 낙상 의심 — 로봇카가 판단하지 못했어요"
        const val UNJUDGED_NOTIFIED_TITLE = "⚠ 낙상 의심 — 로봇카가 판단하지 못해 보호자에게 알렸어요"

        /** 같은 낙상으로 조금 전에 이미 보호자에게 알렸을 때 (#257) */
        const val ALREADY_NOTIFIED = "조금 전에 이미 보호자에게 알렸어요"

        /** "쿵!" 보러 왔는데 판단하지 못했을 때 남기는 기록 (#257) */
        const val CHECK_UNJUDGED = "🐶 무슨 소리가 들려서 와봤는데, 카메라로 판단하지 못했어요"

        /** "쿵!" 보러 왔는데 괜찮았을 때 남기는 기록 (#45) */
        const val CHECK_OK = "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요"

        private const val CHECK_IN_HEAD = "🐶 무슨 일 있나 보러 가요"

        /** "앱 알림 ✓ · 문자 2명 · 🚑 119 연락(시뮬레이션)" 같은 한 줄 */
        fun describe(o: RobotFallOutcome.Notified): String {
            val app = if (o.alertSaved) "앱 알림 ✓" else "앱 알림 실패"
            val sms = when {
                o.guardiansLoadFailed -> "보호자 목록을 못 읽어 문자 못 보냄" // 0명과 다르다 (#216)
                o.noSmsPermission -> "문자 권한 없음"
                else -> "문자 ${o.smsSent}명"
            }
            return "$app · $sms · 🚑 119 연락(시뮬레이션, 실제로 연락하지 않음)"
        }

        /**
         * 로봇카가 판단하지 못한 결과를 워치에 넘긴다 (#257): "낙상 아님"으로 보이지 않게 `delivered:false`(실패)로.
         * 워치는 이것을 실패로 보여 주고, 보러 오기면 기록만 한다 (CLAUDE.md #216 형식 그대로)
         */
        private fun unjudgedForWatch(result: FallResult, message: String): String = Json.obj(
            linkedMapOf<String, Any?>("confirmed" to false, "delivered" to false, "msg" to message).apply {
                result.ts?.let { put("ts", it) }
                result.impactG?.let { put("impact_g", it) }
            },
        )

        /** 워치에 넘길 결과: 사진은 빼고 확인 여부·안내 한 줄만 */
        private fun forWatch(result: FallResult, message: String): String =
            CarProtocol.fallResultForWatch(result.copy(message = message, photoB64 = null))

        /**
         * 로봇카로 보내지 못한 낙상 의심의 결과 (#216). 워치는 `delivered:false`를 보고 "확인하러 가는 중" 대신
         * 못 갔다고 보여 준다 (없으면 true로 본다). ts·impact_g는 보낸 값 그대로 (워치가 자기 것인지 맞춰 본다).
         */
        fun notDeliveredForWatch(suspected: FallSuspected?): String = Json.obj(
            linkedMapOf<String, Any?>(
                "confirmed" to false,
                "delivered" to false,
                "msg" to NOT_DELIVERED,
            ).apply {
                if (suspected != null) {
                    put("ts", suspected.ts)
                    put("impact_g", suspected.impactG)
                }
            },
        )
    }
}
