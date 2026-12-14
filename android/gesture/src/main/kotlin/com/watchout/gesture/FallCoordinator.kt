// 워치 낙상 흐름의 판단을 한 곳에 모은 순수 Kotlin 클래스 (#215). "괜찮으세요?" 10초·취소(버튼·손목 두 번 돌리기),
// 보러 오기(쿵!·학습 모델·갤럭시 감지 즉시), 갤럭시 낙상 응답 없음, 폰에 보내기 성공·실패, 로봇카 결과·"전달 안 됨"을
// 사건(시각과 함께)으로 받아 화면 상태(Screen)와 할 일(Effect)로 돌려준다. 진동·알림·화면은 워치 FallFlow가 한다.
package com.watchout.gesture

/**
 * 워치 낙상 흐름의 **판단**만 하는 곳 (#215). 전에는 `DemoState.fall`·[FallAlertTimer]·`FallFlow.checkInAt`·
 * `DetectionPipeline`(센서 스레드가 화면 상태를 읽음)에 흩어져 있었다.
 *
 * 쓰는 법: 사건이 생길 때마다 아래 `on…` 함수를 부르고, 돌려받은 [Effect]를 차례로 실행한다.
 * 화면은 [screen]을 그리고, [msUntilTick] 뒤에 [tick]을 부른다 (카운트다운·저절로 닫기).
 * 안드로이드에 기대지 않아서 PC에서 테스트한다 (`FallCoordinatorTest`). 한 스레드(워치 메인)에서만 부른다.
 *
 * 시각은 두 가지를 쓴다.
 * - `nowMs`: **기기가 켜진 뒤 흐른 시간** (워치는 `SystemClock.elapsedRealtime()`). 카운트다운·"방금 불렀나" 판단은 이것으로 한다.
 *   벽시계는 시간대·자동 시각 맞춤으로 뛸 수 있어서 10초 카운트다운이 틀어질 수 있다.
 * - [epochNow]: 메시지의 `ts`(epoch ms)에만 쓴다. 폰·로봇카가 결과를 맞출 때 쓰는 값이다.
 *
 * 규칙 (CLAUDE.md "충격(낙상 의심) 감지", 값은 그대로 옮겼다)
 * - 낙상 의심 → "괜찮으세요?" [COUNTDOWN_MS] 카운트다운. 묻는 중에 또 오면 무시한다.
 *   짧은 진동은 남은 초가 9·6·3으로 바뀔 때 한 번씩, 시작 경고 진동([START_BUZZ_MS]) 동안은 하지 않는다 (#259).
 *   취소가 없으면 폰에 낙상 의심을 보낸다 → 보내기 성공이면 "로봇카가 확인하러 가는 중", 실패면 "폰에 못 보냈어요".
 * - 손목 두 번 돌리기 → 취소하고, 버둥거림일 수 있으니 로봇카가 조용히 보러 온다 (`check`).
 * - 보러 오기(쿵!·학습 모델): 낙상 흐름이 진행 중([busy]: 묻는 중·보내는 중·확인하러 가는 중)이면 그쪽이 맡는다.
 *   결과 화면만 떠 있으면 막지 않는다 (#259). [LOOK_SAME_EVENT_MS] 안에 이미 불렀으면 또 부르지 않는다
 *   ([JoltDetector]도 스스로 5분 쉬지만, 그것은 감지기 쪽 규칙이다. 여기는 손목 돌리기·갤럭시 감지로 부른 뒤를 막는다).
 * - 갤럭시 감지 즉시 보러 오기: 낙상 흐름이 진행 중이거나 [SAMSUNG_SAME_FALL_MS] 안에 이미 불렀으면 부르지 않는다.
 * - 갤럭시 응답 없음 → 묻지 않고 바로 보낸다. 이미 묻는 중·보내는 중·확인 중·확정이면 건너뛴다.
 * - 로봇카 결과: 보러 온 결과([CHECK_IN_WAIT_MS] 안)가 "괜찮음"이고 화면이 없으면 기록만. 그 밖에는 결과 화면.
 * - 폰이 "로봇카에 전달 못 함"(`delivered:false`, [parseResult])을 보내면 "낙상 아님"이 아니라 **실패**로 보여 준다.
 *   조용한 보러 오기였으면 기록만 한다.
 *
 * @param countdownMs "괜찮으세요?" 카운트다운 길이
 * @param epochNow 메시지 `ts`에 넣을 지금 시각 (epoch ms)
 */
class FallCoordinator(
    private val countdownMs: Long = COUNTDOWN_MS,
    private val epochNow: () -> Long = System::currentTimeMillis,
) {
    enum class Phase {
        /** "괜찮으세요?" 카운트다운 중 */
        ASKING,

        /** 폰에 낙상 의심을 보내는 중 (다시 보내기 포함) */
        SENDING,

        /** 폰이 받았다. 로봇카가 확인하러 가는 중 */
        SENT,
        CONFIRMED,
        NOT_CONFIRMED,
        CANCELLED,

        /** 폰에 못 보냈거나, 폰이 로봇카에 전달하지 못했다. 사용자가 닫을 때까지 둔다 */
        FAILED,
    }

    /** 낙상 화면에 보일 것 */
    data class Screen(val phase: Phase, val secondsLeft: Int, val message: String)

    /** 바깥(워치 FallFlow)이 할 일. 순서대로 실행한다 */
    sealed interface Effect {
        /** "괜찮으세요?" 시작: 긴 진동, 전체 화면 알림("괜찮아요" 버튼), 앱 앞으로, 잠시 뒤 화면 켜기 */
        data object StartAsking : Effect

        /** 카운트다운 중 짧은 진동 */
        data object CountdownBuzz : Effect

        /** 묻기를 끝냄 (화면 켜짐 감시 그만). [stopVibration]이면 진동도 멈춘다 */
        data class StopAsking(val stopVibration: Boolean) : Effect

        /** 손목 두 번 돌리기를 알아들었다는 짧은 진동 */
        data object TwistBuzz : Effect

        /** 폰에 낙상 의심 메시지를 보낸다 (`MSG_FALL`). 결과는 [onSendResult]로 알려 준다 */
        data class Send(val ts: Long, val impactG: Float, val source: String) : Effect {
            val json: String get() = CarProtocol.fallSuspected(ts, impactG, source)
        }

        /** 낙상 알림 (버튼 없음, 화면 밖에서도 보이게) */
        data class Notify(val title: String, val text: String) : Effect

        /** 낙상 알림 지우기 */
        data object CancelNotification : Effect

        /** 꺼진 화면을 켠다 (꼭 보여야 하는 결과) */
        data object WakeScreen : Effect

        /** 실패를 알리는 강한 진동 */
        data object FailBuzz : Effect

        /** 화면 기록 한 줄 */
        data class Log(val text: String) : Effect
    }

    /**
     * 폰이 워치에 넘긴 로봇카 결과 (`MSG_FALL_RESULT`).
     * @property delivered false면 폰이 로봇카에 낙상 의심을 **전달하지 못했다** (로봇카 연결 안 됨 등, #215). 없으면 true
     * @property ts 결과가 가리키는 낙상 의심 시각 (폰이 넣었을 때만)
     */
    data class Result(val confirmed: Boolean, val delivered: Boolean, val message: String, val ts: Long?)

    // ── 상태 ──

    var screen: Screen? = null
        private set

    /** "괜찮으세요?"를 묻는 중인가 (손목 두 번 돌리기를 볼 때) */
    val asking: Boolean get() = screen?.phase == Phase.ASKING

    /**
     * 낙상 흐름이 **진행 중**인가: 묻는 중·보내는 중·로봇카가 확인하러 가는 중 (그동안 제스처·보러 오기·갤럭시 즉시 보러 오기는 쉰다).
     * 결과 화면("폰에 못 보냈어요"·"알렸어요"·"낙상 아님"·"괜찮다고 하셔서")은 떠 있어도 막지 않는다 (#259).
     * 전에는 화면이 떠 있기만 하면 막아서, 사용자가 쓰러져 실패 화면을 닫지 못하면 몇 시간이고 로봇카가 보러 오지 않았다.
     * "확인하러 가는 중"([Phase.SENT])은 로봇카가 이미 오고 있어서 막고, [SENT_TIMEOUT_MS] 뒤 저절로 닫히므로 오래 막지 않는다.
     */
    val busy: Boolean get() = screen?.phase.let { it == Phase.ASKING || it == Phase.SENDING || it == Phase.SENT }

    private val timer = FallAlertTimer(countdownMs)
    private var impactG = 0f
    private var source = ""

    /** 보러 오기를 부른 때(nowMs)와 그 메시지 ts. 결과를 기다리는 중. 없으면 null */
    private var checkInAt: Long? = null
    private var checkInTs: Long? = null

    /** 보내는 중·보낸 낙상 의심 (묻고 보낸 것 또는 갤럭시 응답 없음) */
    private var pending: PendingFall? = null

    /** 지금 화면을 저절로 닫을 때(nowMs). 없으면 null */
    private var closeAt: Long? = null

    /** 카운트다운을 시작한 때(nowMs)와 마지막으로 짧게 진동한 남은 초. 진동은 초가 바뀔 때 한 번만 (#259) */
    private var askedAt = 0L
    private var lastBuzzLeft = -1

    private data class PendingFall(val ts: Long, val sentMessage: String, val notifyText: String)

    // ── 낙상 의심 → "괜찮으세요?" ──

    /** 우리 감지·시험 버튼의 낙상 의심 → "괜찮으세요?" 카운트다운. 이미 묻는 중이면 무시 */
    fun onFallSuspected(nowMs: Long, impactG: Float, source: String): List<Effect> {
        if (asking) return emptyList()
        this.impactG = impactG
        this.source = source
        timer.reset()
        timer.start(nowMs)
        askedAt = nowMs
        lastBuzzLeft = -1
        closeAt = null
        screen = Screen(Phase.ASKING, timer.secondsLeft(nowMs), ASK_MESSAGE)
        return listOf(Effect.Log("⚠ 낙상 의심 (${"%.1f".format(impactG)}g)"), Effect.StartAsking)
    }

    /** "괜찮아요" 버튼·알림 버튼: 묻는 중이면 취소, 아니면 화면만 닫는다 (로봇카 확인은 계속된다) */
    fun onCancel(nowMs: Long): List<Effect> {
        val out = mutableListOf<Effect>()
        if (timer.cancel()) {
            screen = Screen(Phase.CANCELLED, 0, "괜찮다고 하셔서 알리지 않았어요")
            closeAt = nowMs + CANCELLED_CLOSE_MS
            out += Effect.StopAsking(stopVibration = true)
            out += Effect.Log("🙆 괜찮아요 (취소)")
        } else {
            screen = null
            closeAt = null
            out += Effect.StopAsking(stopVibration = false)
        }
        out += Effect.CancelNotification
        return out
    }

    /**
     * "괜찮으세요?"를 묻는 동안 손목을 빠르게 두 번 돌렸다 (#141). 취소처럼 끝내되,
     * 쓰러진 사람의 버둥거림일 수도 있으니 로봇카가 **조용히 한 번 보러 온다**.
     */
    fun onTwist(nowMs: Long): List<Effect> {
        if (!asking) return emptyList()
        return onCancel(nowMs) + Effect.TwistBuzz + Effect.Log("🙆 손목 두 번 돌려 괜찮아요") +
            checkIn(nowMs, impactG, "🐶 그래도 로봇카가 한 번 보러 와요")
    }

    // ── 보러 오기·갤럭시 낙상 ──

    /** "보러 오기" 감지([JoltDetector]: 쿵! 뒤 가만히·크게 내려감·학습 모델) → 로봇카가 묻지 않고 조용히 온다 */
    fun onJolt(nowMs: Long, jolt: JoltDetector.Jolt): List<Effect> {
        if (busy) return emptyList() // 같은 넘어짐으로 이미 묻는 중·보내는 중·확인하러 가는 중이면 그쪽이 맡는다
        if (recentlyCalled(nowMs, LOOK_SAME_EVENT_MS)) return listOf(Effect.Log("· 보러 오기: 방금 이미 불렀어요"))
        val why = when (jolt.reason) {
            JoltDetector.Reason.STILL -> "쿵! 뒤 15초 가만히"
            JoltDetector.Reason.DROP -> "쿵! 뒤 손목이 크게 내려감"
            JoltDetector.Reason.MODEL -> "학습 모델이 넘어진 것 같대요"
        }
        return checkIn(nowMs, jolt.impactG, "🐶 $why (${"%.1f".format(jolt.impactG)}g) → 로봇카가 보러 와요")
    }

    /** 갤럭시 워치가 넘어짐을 감지한 즉시 → 사용자가 답하기 전에 로봇카가 보러 온다 */
    fun onSamsungCheck(nowMs: Long): List<Effect> {
        if (busy) return emptyList()
        if (recentlyCalled(nowMs, SAMSUNG_SAME_FALL_MS)) return listOf(Effect.Log("· 갤럭시 낙상 감지: 로봇카가 이미 보러 오는 중"))
        return checkIn(nowMs, 0f, "🐶 갤럭시가 넘어짐을 감지했어요 → 로봇카가 보러 와요")
    }

    /**
     * 갤럭시 낙상 감지에 30초간 응답이 없었다 → 삼성 화면이 이미 물었으니 바로 보낸다.
     * 이미 묻는 중·보내는 중·확인 중이거나, 바로 보러 온 로봇카가 이미 쓰러짐을 확정했으면 건너뛴다.
     */
    fun onSamsungFall(nowMs: Long): List<Effect> {
        val phase = screen?.phase
        if (phase == Phase.ASKING || phase == Phase.SENDING || phase == Phase.SENT || phase == Phase.CONFIRMED) {
            return listOf(Effect.Log("· 삼성 낙상 감지: 이미 처리 중이라 건너뜀"))
        }
        return sendFall(
            nowMs, 0f, CarProtocol.SOURCE_SAMSUNG,
            sentMessage = "갤럭시 낙상 감지 → 로봇카가 확인하러 가는 중…",
            notifyText = "갤럭시 워치 낙상 감지에 응답이 없어 카메라로 확인합니다",
            log = "🆘 갤럭시 워치 낙상 감지 → 폰 → 로봇카에 확인 요청",
        )
    }

    // ── 폰에 보낸 결과·로봇카 결과 ──

    /** 폰에 보낸 메시지([Effect.Send])가 닿았나 ([ok]), 다시 보내기까지 다 해 본 뒤에 한 번 */
    fun onSendResult(nowMs: Long, ts: Long, ok: Boolean): List<Effect> {
        val p = pending
        if (p != null && p.ts == ts) {
            val phase = screen?.phase
            if (ok) {
                if (phase != Phase.SENDING) return emptyList()
                screen = Screen(Phase.SENT, 0, p.sentMessage)
                closeAt = nowMs + SENT_TIMEOUT_MS
                return listOf(Effect.Notify("로봇카가 확인하러 가는 중", p.notifyText))
            }
            // 사용자가 "보내는 중" 화면을 닫았어도 실패는 알린다. 새로 묻는 중이면 그쪽을 두고 기록만
            if (phase != Phase.SENDING && phase != null) return listOf(Effect.Log("⚠ 낙상 의심을 폰에 못 보냈어요"))
            pending = null
            return fail(
                "폰에 못 보냈어요\n폰이 가까이 있고 블루투스가 켜져 있는지 확인해 주세요",
                "폰에 못 보냈어요",
                "⚠ 낙상 의심을 폰에 못 보냈어요 (폰 연결 없음)",
            )
        }
        if (ts == checkInTs && !ok) {
            // 조용한 보러 오기라 화면은 띄우지 않는다. 다음 보러 오기는 막지 않는다
            checkInAt = null
            checkInTs = null
            return listOf(Effect.Log("⚠ 보러 오기를 폰에 못 보냈어요 (폰 연결을 확인해 주세요)"))
        }
        return emptyList()
    }

    /** 로봇카의 확인 결과 (폰이 전달한 `MSG_FALL_RESULT` JSON). 형식이 틀리면 무시 */
    fun onResult(nowMs: Long, json: String): List<Effect> {
        val r = parseResult(json) ?: return emptyList()
        val wasCheckIn = recentlyCalled(nowMs, CHECK_IN_WAIT_MS)
        if (!r.delivered) return onUndelivered(r, wasCheckIn)
        checkInAt = null
        checkInTs = null
        // "쿵!" 보러 온 결과가 괜찮음이면 팝업 없이 기록만 (#45)
        if (wasCheckIn && !r.confirmed && screen == null) {
            return listOf(Effect.Log(r.message.ifEmpty { "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요" }))
        }
        val title = if (r.confirmed) "보호자에게 알렸어요" else "낙상이 아니었어요"
        // 지난 일의 결과가 묻는 중에 왔으면 "괜찮으세요?"를 덮지 않는다 (카운트다운은 그대로 이어진다)
        if (asking) return listOf(Effect.Log(if (r.confirmed) "📨 앞선 낙상 확인 → 보호자 알림" else "👀 앞선 일은 낙상 아님"), Effect.Notify(title, r.message))
        pending = null
        screen = Screen(
            if (r.confirmed) Phase.CONFIRMED else Phase.NOT_CONFIRMED,
            0,
            r.message.ifEmpty { if (r.confirmed) "보호자에게 알렸어요" else "쓰러진 모습이 보이지 않았어요" },
        )
        val out = mutableListOf<Effect>(Effect.Log(if (r.confirmed) "📨 낙상 확인 → 보호자 알림" else "👀 낙상 아님"))
        if (r.confirmed) out += Effect.WakeScreen // 보호자에게 알렸다는 것은 꼭 보이게
        out += Effect.Notify(title, r.message)
        // "낙상 아님"은 잠깐 보여 주고 닫는다. "알렸어요"는 사용자가 닫을 때까지 둔다
        closeAt = if (r.confirmed) null else nowMs + RESULT_CLOSE_MS
        return out
    }

    // ── 시간 ──

    /** 시간을 흘려보낸다: 카운트다운 화면·진동, 10초가 지나면 보내기, 저절로 닫기 */
    fun tick(nowMs: Long): List<Effect> {
        if (timer.phase == FallAlertTimer.Phase.COUNTDOWN) {
            if (timer.tick(nowMs) == FallAlertTimer.Phase.SEND) {
                timer.reset() // 보내기는 한 번만. 이제 "괜찮아요"는 화면만 닫는다
                return listOf(Effect.StopAsking(stopVibration = false)) + sendFall(
                    nowMs, impactG, source,
                    sentMessage = "로봇카가 확인하러 가는 중…",
                    notifyText = "카메라로 상태를 확인합니다",
                    log = "🚗 폰 → 로봇카에 낙상 확인 요청",
                )
            }
            val left = timer.secondsLeft(nowMs)
            screen = Screen(Phase.ASKING, left, ASK_MESSAGE)
            // 남은 초가 3의 배수로 **바뀔 때 한 번만** 짧게 진동한다 (#259). 전에는 250ms 틱마다 `left % 3 == 0`을 봐서
        // 9·6·3초마다 1초 안에 4번 울렸고, 9초 진동이 시작 경고 진동([START_BUZZ_PATTERN])을 끊었다.
        // 시작 경고가 끝나기 전(9초 표시 동안)은 울리지 않는다
        if (left % 3 != 0 || left == lastBuzzLeft || nowMs - askedAt < START_BUZZ_MS) return emptyList()
        lastBuzzLeft = left
        return listOf(Effect.CountdownBuzz)
        }
        val at = closeAt ?: return emptyList()
        if (nowMs < at) return emptyList()
        closeAt = null
        val phase = screen?.phase ?: return emptyList()
        screen = null
        val out = mutableListOf<Effect>(Effect.CancelNotification)
        if (phase == Phase.SENT) out += Effect.Log("· 로봇카 확인 결과가 오지 않아 화면을 닫았어요 (폰·로봇카 연결을 확인해 주세요)")
        return out
    }

    /** 다음 [tick]까지 기다릴 시간(ms). 할 일이 없으면 null */
    fun msUntilTick(nowMs: Long): Long? = when {
        asking -> TICK_MS
        else -> closeAt?.let { (it - nowMs).coerceAtLeast(0) }
    }

    /**
     * 감지를 끌 때. 묻는 중이었으면 **화면과 알림을 정리하고 보내지 않는다** (#138: "괜찮으세요?"가 멈춘 채 남던 문제).
     * 그 밖의 화면(확인 중·결과)은 그대로 둔다.
     */
    fun release(): List<Effect> {
        closeAt = null
        return onDetectionOff()
    }

    /**
     * 서비스는 그대로 돌면서(로봇카 연결 때문에 제스처는 계속) 낙상 감지만 껐을 때 (#259).
     * 묻는 중이면 [release]처럼 정리하고 보내지 않는다. 그 밖의 화면과 저절로 닫기는 그대로 둔다.
     */
    fun onDetectionOff(): List<Effect> {
        if (!timer.cancel() && !asking) return emptyList()
        screen = null
        closeAt = null
        return listOf(
            Effect.StopAsking(stopVibration = true),
            Effect.CancelNotification,
            Effect.Log("· 감지가 꺼져서 낙상 확인을 멈췄어요"),
        )
    }

    // ── 내부 도움 함수 ──

    private fun recentlyCalled(nowMs: Long, withinMs: Long): Boolean = checkInAt?.let { nowMs - it < withinMs } == true

    /** 로봇카가 묻지 않고 보러 와서 카메라로 확인한다 (source "check"). 쓰러져 있으면 그때 보호자에게 알린다 */
    private fun checkIn(nowMs: Long, impactG: Float, logLine: String): List<Effect> {
        val ts = epochNow()
        checkInAt = nowMs
        checkInTs = ts
        return listOf(Effect.Send(ts, impactG, CarProtocol.SOURCE_CHECK), Effect.Log(logLine))
    }

    private fun sendFall(nowMs: Long, impactG: Float, source: String, sentMessage: String, notifyText: String, log: String): List<Effect> {
        val ts = epochNow()
        pending = PendingFall(ts, sentMessage, notifyText)
        screen = Screen(Phase.SENDING, 0, "폰에 보내는 중…")
        closeAt = null
        return listOf(Effect.Send(ts, impactG, source), Effect.Log(log))
    }

    /** 폰이 로봇카에 전달하지 못했다 (`delivered:false`) */
    private fun onUndelivered(r: Result, wasCheckIn: Boolean): List<Effect> {
        val message = r.message.ifEmpty { "로봇카에 연결되지 않아 확인하러 못 가요" }
        val forCheckIn = if (r.ts != null) r.ts == checkInTs else wasCheckIn && screen == null
        if (forCheckIn) {
            checkInAt = null
            checkInTs = null
            return listOf(Effect.Log("⚠ 보러 오기: $message"))
        }
        // 지난 일의 결과가 늦게 왔거나 새로 묻는 중이면 그 화면을 덮지 않는다
        val forPending = r.ts == null || r.ts == pending?.ts
        if (!forPending || asking) return listOf(Effect.Log("⚠ $message"))
        pending = null
        return fail(message, "로봇카가 확인하러 못 가요", "⚠ 로봇카에 전달 안 됨: $message")
    }

    private fun fail(message: String, title: String, log: String): List<Effect> {
        screen = Screen(Phase.FAILED, 0, message)
        closeAt = null // 사용자가 닫을 때까지 둔다
        return listOf(Effect.Log(log), Effect.WakeScreen, Effect.FailBuzz, Effect.Notify(title, message))
    }

    companion object {
        const val COUNTDOWN_MS = 10_000L
        const val ASK_MESSAGE = "괜찮으세요?"

        /** "괜찮으세요?" 시작 경고 진동 (쉼·울림 ms, 워치 FallFlow가 그대로 쓴다) */
        val START_BUZZ_PATTERN = longArrayOf(0, 500, 300, 500, 300, 500)

        /** 시작 경고 진동 길이. 이 시간 안에는 카운트다운 진동을 하지 않는다 (경고를 끊지 않게, #259) */
        val START_BUZZ_MS = START_BUZZ_PATTERN.sum()

        /** 카운트다운 화면을 고치는 간격 */
        const val TICK_MS = 250L

        /** "괜찮다고 하셔서 알리지 않았어요"를 보여 주는 시간 */
        const val CANCELLED_CLOSE_MS = 3_000L

        /** "로봇카가 확인하러 가는 중" 화면을 결과 없이 두는 최대 시간 */
        const val SENT_TIMEOUT_MS = 3 * 60 * 1000L

        /** "낙상이 아니었어요" 화면을 보여 주는 시간 */
        const val RESULT_CLOSE_MS = 30_000L

        /** 보러 오기를 보낸 뒤 이 시간 안에 온 결과는 보러 온 결과로 본다 */
        const val CHECK_IN_WAIT_MS = 5 * 60 * 1000L

        /** 보러 오기 뒤 이 시간 안에 갤럭시 낙상 감지가 오면 같은 넘어짐으로 본다 */
        const val SAMSUNG_SAME_FALL_MS = 60_000L

        /** 보러 오기를 이미 부른 뒤 이 시간 안의 보러 오기는 같은 일로 본다 ([JoltDetector]의 쉬는 시간과 같음) */
        const val LOOK_SAME_EVENT_MS = 5 * 60 * 1000L

        /**
         * `MSG_FALL_RESULT` 읽기. 로봇카 결과 모양([CarProtocol.parseFallResult])에 폰이 붙이는 `delivered`를 더 본다 (#215).
         * `delivered`가 없으면 전달된 것(true)으로 본다 (옛 폰 앱). 형식이 틀리면 null.
         */
        fun parseResult(json: String): Result? {
            val r = CarProtocol.parseFallResult(json) ?: return null
            val delivered = runCatching { Json.parseFlat(json)["delivered"] as? Boolean }.getOrNull() ?: true
            return Result(r.confirmed, delivered, r.message, r.ts)
        }
    }
}
