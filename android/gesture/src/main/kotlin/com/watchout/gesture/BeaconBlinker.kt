// 워치·폰 빛 신호(#102)의 시간 계산: 지금 밝아야 하나 어두워야 하나, 언제 끝나나.
// 화면 그리기는 워치(wear Beacon)·폰(mobile PhoneBeacon)이 하고, 여기는 순수 계산이라 PC에서 테스트한다.
// 로봇카 도착하면 끄기(#105), 폰에서 보낸 명령으로 켜고 끄기(#125), 시간으로 안 끄기(#157·#172),
// 로봇카에 연결 안 됐으면 안 켜기·연결이 끊기면 끄기·사용자가 화면을 끄면 끄기(#242).
package com.watchout.gesture

/**
 * 워치 빛 신호 (#102): "이리 와"를 보내면 워치 화면을 정해진 빠르기로 깜빡여서,
 * 로봇카가 제자리에서 돌며 팔 카메라로 그 빛을 찾게 한다.
 *
 * 이 클래스는 **시간 계산만** 한다 (지금 화면이 밝아야 하나 어두워야 하나, 언제 끝나나).
 * 화면을 그리는 일은 워치 앱이 한다. 그래서 안드로이드 없이 PC에서 테스트할 수 있다.
 *
 * 빛 신호 규격 (CLAUDE.md "워치 빛 신호"와 같아야 한다. 팔 카메라가 이 빠르기를 찾는다)
 * - 흰 화면 [HALF_PERIOD_MS] 켜짐 → 검은 화면 [HALF_PERIOD_MS] 꺼짐 → 반복 (1초에 2번)
 * - **시간으로 끄지 않는 것이 기본**이다 ([maxDurationMs] = null, 폰 #157 · 워치 #172, #215). 꺼지는 때는 화면 누름,
 *   로봇카 도착([onCarState]), 다른 명령뿐이다. [maxDurationMs]에 값을 주면 그 시간 뒤 저절로 꺼진다 (시험용).
 * - 깜빡임은 **1초에 3번을 넘지 않는다** ([MAX_FLASHES_PER_SECOND]). 빠른 깜빡임은 광과민성 발작을 일으킬 수 있다.
 *   그래서 이보다 빠른 값은 만들 때 막는다.
 *
 * 쓰는 법: [start] → 화면이 [tick]을 불러 지금 밝기를 받고, [msUntilChange] 뒤에 다시 부른다 → [stop] 또는 로봇카 도착.
 * 로봇카 상태가 바뀔 때마다 [onCarState]를 부르면, 로봇카가 도착(멈춤)했을 때 저절로 꺼진다 (#105).
 * 폰 ↔ 로봇카 연결이 바뀔 때마다 [onCarLink]를 부르면, 연결이 끊긴 채 [LINK_LOST_GRACE_MS]가 지나면 꺼진다 (#242).
 */
class BeaconBlinker(
    val halfPeriodMs: Long = HALF_PERIOD_MS,
    val maxDurationMs: Long? = null,
) {
    init {
        // 켜짐+꺼짐 한 번이 1초에 3번을 넘으면 안 된다 → 한 번(2 × halfPeriod)이 1000/3ms 이상
        require(2 * halfPeriodMs * MAX_FLASHES_PER_SECOND >= 1000) {
            "깜빡임이 너무 빨라요 (1초에 ${MAX_FLASHES_PER_SECOND}번 이하로)"
        }
        require(maxDurationMs == null || maxDurationMs > 0) { "maxDurationMs must be positive" }
    }

    enum class Light { OFF, BRIGHT, DARK }

    /** 워치가 명령을 보냈을 때 빛 신호를 어떻게 할지 ([forWatchCommand], #242) */
    enum class WatchSend {
        START,
        STOP,
        NOT_CONNECTED,
        NONE,

        /** 가져와·물어와인데 로봇카가 이미 주인 앞이라 켜지 않음 (#297) */
        AT_OWNER,

        /** 이미 깜빡이는 중에 또 "이리 와": 처음부터 다시 세지 않고 그대로 둔다 (#300) */
        KEEP,
    }

    /** 폰이 워치 명령을 막았을 때([WatchLink.MSG_CMD_BLOCKED]) 빛 신호를 어떻게 되돌릴지 (#300) */
    enum class BlockedUndo {
        /** 막힌 명령으로 켠 빛을 끈다 */
        STOP,

        /** 막힌 명령으로 끈 빛을 다시 켠다 */
        RESTART,
        NONE,
    }

    // ── 상태 ──

    /** 깜빡이는 중인가 (시간이 끝났거나 멈췄으면 false) */
    var active = false
        private set
    private var startedMs = 0L

    /** 깜빡이기 시작한 뒤 로봇카가 한 번이라도 움직였나 ([onCarState]) */
    private var carMoved = false

    /** 폰 ↔ 로봇카 연결이 끊긴(연결 중·끊김) 때. 연결돼 있으면 null ([onCarLink], #242) */
    private var linkLostAtMs: Long? = null

    /** 마지막으로 꺼진 까닭이 로봇카 연결 끊김인가 (화면 기록 글을 고를 때 본다, #242) */
    var stoppedByLinkLoss = false
        private set

    // ── 켜기·끄기 ──

    /** 깜빡임을 (다시) 시작한다. 깜빡이는 중에 다시 부르면 처음부터 다시 센다 ("이리 와"를 또 보냈을 때) */
    fun start(nowMs: Long) {
        active = true
        startedMs = nowMs
        carMoved = false
        linkLostAtMs = null
        stoppedByLinkLoss = false
    }

    /**
     * 폰 ↔ 로봇카 연결 상태를 받았다 (#242). 이걸로 **바로** 껐으면 true.
     *
     * - [LinkState.OFF](폰이 연결을 끊음): 로봇카가 빛을 찾으러 올 수 없으니 바로 끈다 (#215).
     * - [LinkState.ERROR]·[LinkState.CONNECTING](끊겨서 다시 붙는 중, 로봇카 프로그램 꺼짐 등): 잠깐 끊겼다
     *   다시 붙을 수 있으니 [LINK_LOST_GRACE_MS] 동안은 기다린다. 그동안 다시 붙지 않으면 [tick]이 끈다.
     *   (로봇카는 폰과 끊겨도 하던 다가가기를 계속하지만, 도착 소식을 못 받으니 빛이 영영 안 꺼질 수 있다)
     * - [LinkState.CONNECTED]: 기다리던 것을 지운다.
     * 빛 신호 테스트(로봇카 없이 깜빡이기)에는 부르지 않는다.
     */
    fun onCarLink(state: LinkState, nowMs: Long): Boolean {
        if (!active) return false
        when (state) {
            LinkState.CONNECTED -> linkLostAtMs = null
            LinkState.OFF -> {
                active = false
                stoppedByLinkLoss = true
                return true
            }
            LinkState.ERROR, LinkState.CONNECTING -> if (linkLostAtMs == null) linkLostAtMs = nowMs
        }
        return false
    }

    /**
     * 사용자가 화면을 껐다 (옆 버튼·손바닥으로 덮기, #242). 깜빡이고 있었으면 끄고 true.
     * 화면을 끈 건 "그만 깜빡여"라는 뜻으로 본다. 화면을 다시 켜서 깜빡임을 이어 가지 않는다.
     */
    fun onScreenOff(): Boolean = stop()

    /**
     * 로봇카 상태(`status`의 `state`: idle·moving·arrived·stopped·checking 등)를 받았다. 이걸로 빛을 껐으면 true (#105).
     *
     * 규칙: 깜빡이기 시작한 뒤 로봇카가 **일하는 상태(moving 등)를 한 번이라도 보였다가 서 있는 상태로 돌아오면**
     * 도착(arrived)한 것, 또는 장애물(stopped)·시간 끝(idle)으로 멈춘 것으로 보고 끈다.
     * 어느 쪽이든 차가 섰으니 더 찾을 빛이 필요 없다.
     * - "서 있는 상태"는 [CarProtocol.isCarFree]와 같은 목록을 쓴다 (idle·arrived·stopped·not_found 등).
     *   목록을 따로 두면 로봇카에 새 상태가 생길 때 한쪽만 고치게 되기 때문이다.
     * - 시작 직후의 서 있는 상태는 무시한다. "이리 와"가 아직 로봇카에 닿기 전이라 출발 전(또는 지난번 도착) 상태이기 때문이다.
     * - 로봇카 상태를 모르면(null, 옛 폰 앱) 아무것도 하지 않는다 → 화면 누름·다른 명령(시간 끝을 줬으면 그때)으로만 꺼진다.
     */
    fun onCarState(state: String?): Boolean {
        if (!active || state == null) return false
        if (!CarProtocol.isCarFree(state)) {
            carMoved = true
            return false
        }
        if (!carMoved) return false
        active = false
        return true
    }

    /**
     * 로봇카가 주인 앞인지(차 `at_owner`, #297)를 받았다. 이걸로 빛을 껐으면 true.
     *
     * 규칙: 깜빡이는 중에 로봇카가 **주인 앞이 아니었다가([wasAtOwner] false) 주인 앞이 되면** 끈다.
     * 이리 와·가져와·물어와 등 어떤 명령으로 켰든 같다: 로봇카가 사람 앞에 왔으니 더 찾을 빛이 필요 없다 (2026-12-16 사용자 결정).
     * - **바뀐 순간만** 본다. 이미 주인 앞인 채로 이리 와를 보냈으면 끄지 않는다: 차가 빛으로 주인을 다시 찾는 중이다
     *   (주인 앞 기억은 차가 안 움직였는지만 보므로, 사람이 자리를 옮겼을 수 있다). 그때는 차가 도착하면 [onCarState]가 끈다.
     * - 지난 값([wasAtOwner])은 부르는 쪽이 기억한다 (깜빡임을 새로 켤 때마다 이 객체를 새로 만들기 때문이다).
     */
    fun onCarAtOwner(atOwner: Boolean, wasAtOwner: Boolean): Boolean {
        if (!active || !atOwner || wasAtOwner) return false
        active = false
        return true
    }

    /** 멈춘다. 깜빡이고 있었으면 true */
    fun stop(): Boolean {
        val was = active
        active = false
        return was
    }

    // ── 화면이 부르는 시간 계산 ──

    /**
     * 지금 화면 밝기. 최대 시간([maxDurationMs])을 줬고 지났으면 여기서 멈추고 [Light.OFF]를 준다.
     * 시작 순간은 밝게 시작한다 (0 ~ halfPeriod: 밝음, halfPeriod ~ 2×halfPeriod: 어두움, …).
     */
    fun tick(nowMs: Long): Light {
        if (!active) return Light.OFF
        val lost = linkLostAtMs
        if (lost != null && nowMs - lost >= LINK_LOST_GRACE_MS) { // 연결이 끊긴 채 오래 지남 (#242)
            active = false
            stoppedByLinkLoss = true
            return Light.OFF
        }
        val elapsed = (nowMs - startedMs).coerceAtLeast(0)
        if (maxDurationMs != null && elapsed >= maxDurationMs) {
            active = false
            return Light.OFF
        }
        return if ((elapsed / halfPeriodMs) % 2 == 0L) Light.BRIGHT else Light.DARK
    }

    /** 다음에 밝기가 바뀌는(또는 시간이 끝나는) 때까지 남은 시간(ms). 깜빡이지 않으면 null */
    fun msUntilChange(nowMs: Long): Long? {
        if (!active) return null
        val elapsed = (nowMs - startedMs).coerceAtLeast(0)
        val nextFlip = (elapsed / halfPeriodMs + 1) * halfPeriodMs
        val end = maxDurationMs ?: return nextFlip - elapsed
        if (elapsed >= end) return 0
        return minOf(nextFlip, end) - elapsed
    }

    /** 남은 시간(초, 올림). 깜빡이지 않으면 0, 끝나는 시간이 없으면(기본) null */
    fun secondsLeft(nowMs: Long): Int? {
        if (!active) return 0
        val end = maxDurationMs ?: return null
        val left = end - (nowMs - startedMs).coerceAtLeast(0)
        return ((left + 999) / 1000).coerceAtLeast(0L).toInt()
    }

    companion object {
        // ── 빛 신호 규격 (CLAUDE.md "워치 빛 신호") ──

        /** 흰 화면·검은 화면 한 번의 길이. 1초에 2번 깜빡인다 */
        const val HALF_PERIOD_MS = 250L

        /** 광과민성 발작을 막는 상한. 이보다 빠른 깜빡임은 [BeaconBlinker]를 만들 때 막는다 */
        const val MAX_FLASHES_PER_SECOND = 3

        /** 폰 ↔ 로봇카 연결이 끊긴 채(연결 중·끊김) 이만큼 지나면 빛을 끈다 (#242). 잠깐 다시 붙는 것은 기다린다 */
        const val LINK_LOST_GRACE_MS = 10_000L

        // ── 어떤 명령이 빛을 켜고 끄나 ──

        /**
         * 이 명령을 보낼 때 빛 신호를 켜나? 로봇카가 사용자를 찾아와야 하는 "이리 와"(`approach`)와
         * 물건을 가져다줄 주인을 찾아야 하는 가져오기·물어와(`grab`, 2026-12-15 사용자 결정. 전에는 2026-12-08 팀 합의로 안 켬)
         */
        fun startsFor(wireCmd: String?): Boolean = wireCmd in STARTS

        private val STARTS = setOf("approach", "grab")

        /**
         * 로봇카가 주인 앞(이리 와로 선 자리에서 안 움직임, 차 `at_owner`)이면 빛을 켜지 않는 명령 (#297).
         * 가져와·물어와(`grab`)는 이미 주인 앞이면 사람을 다시 찾을 필요가 없다 (2026-12-16 사용자 결정).
         * "이리 와"(`approach`)는 그대로 켠다: 사용자가 일부러 다시 부른 것이다.
         */
        fun skippedAtOwner(wireCmd: String?): Boolean = wireCmd == "grab"

        /**
         * [startsFor]에 로봇카가 주인 앞인지([carAtOwner])까지 본다 (#297). 주인 앞이면 가져와·물어와는 켜지 않는다.
         * 끄는 쪽([stopsFor])은 바꾸지 않는다: 주인 앞에서 보낸 가져와가 다른 빛을 끄지도 않는다.
         */
        fun startsFor(wireCmd: String?, carAtOwner: Boolean): Boolean =
            startsFor(wireCmd) && !(carAtOwner && skippedAtOwner(wireCmd))

        /**
         * 깜빡이는 중에 이 명령을 보내면 빛을 끄나? "이리 와"가 아닌 다른 명령(멈춰, 돌기 등)을 보냈다는 건
         * 사용자가 차를 직접 움직이겠다는 뜻이라 찾기를 그만둔다.
         */
        fun stopsFor(wireCmd: String?): Boolean = wireCmd != null && !startsFor(wireCmd)

        /**
         * **워치**(제스처·버튼·음성)가 명령을 보냈을 때 빛을 켤지 끌지 (#242).
         * "이리 와"라도 폰이 알려 준 로봇카 연결이 [carConnected]가 아니면 켜지 않는다([WatchSend.NOT_CONNECTED]).
         * 로봇카가 명령을 못 받아 오지 않으면 빛이 시간으로 꺼지지 않아(#172) 몇십 분씩 깜빡였기 때문이다 (2026-12-10 실물).
         * 연결 상태를 아직 모를 때(폰이 상태를 한 번도 안 알려 줌)도 연결 안 됨으로 본다.
         * 폰이 보낸 빛 알림([WatchLink.MSG_BEACON])은 폰이 로봇카에 실제로 보낸 뒤에만 오니 이 판단을 거치지 않는다.
         * 가져와·물어와는 폰이 알려 준 로봇카가 주인 앞([carAtOwner])이면 켜지 않는다([WatchSend.AT_OWNER], #297).
         */
        fun forWatchCommand(
            wireCmd: String?,
            carConnected: Boolean,
            blinking: Boolean = false,
            carAtOwner: Boolean = false,
        ): WatchSend = when {
            startsFor(wireCmd) -> when {
                !carConnected -> WatchSend.NOT_CONNECTED
                // 가져와·물어와인데 로봇카가 이미 주인 앞이면 켜지 않는다 (#297)
                !startsFor(wireCmd, carAtOwner) -> WatchSend.AT_OWNER
                // 이미 깜빡이는 중이면 처음부터 다시 세지 않는다 (#300). 다시 세면 "움직였다" 기억이 지워져
                // 로봇카가 와서 서도 꺼지지 않았다 (잘못 잡힌 제스처가 "이리 와"를 되풀이할 때)
                blinking -> WatchSend.KEEP
                else -> WatchSend.START
            }
            stopsFor(wireCmd) -> WatchSend.STOP
            else -> WatchSend.NONE
        }

        /** 워치가 보낸 명령을 폰이 막았다고 알려 올 때, 이만큼 안에 그 명령으로 바꾼 빛만 되돌린다 */
        const val UNDO_WINDOW_MS = 10_000L

        /**
         * 폰이 워치 명령 [blockedCmd]를 막았다 (#300: 로봇카가 일하는 중·물어와 중·같은 명령 되풀이·낙상 화면).
         * 워치는 보내면서 먼저 빛을 켜거나 껐으니([forWatchCommand]) 되돌린다.
         * - 그 명령으로 빛을 켰으면([lastSend] START) 끈다: 로봇카는 안 오는데 깜빡이면 안 된다
         * - 그 명령으로 깜빡이던 빛을 껐으면([lastSend] STOP, [wasBlinking]) 다시 켠다: 물어와 중 잘못 잡힌 손짓이
         *   주인을 찾던 빛을 꺼 버리지 않게
         * - 다른 명령이거나 [UNDO_WINDOW_MS]보다 오래됐으면 그대로 둔다
         */
        fun undoForBlocked(
            lastSend: WatchSend?,
            lastCmd: String?,
            wasBlinking: Boolean,
            blockedCmd: String?,
            sinceMs: Long,
        ): BlockedUndo = when {
            blockedCmd == null || blockedCmd != lastCmd || sinceMs !in 0..UNDO_WINDOW_MS -> BlockedUndo.NONE
            lastSend == WatchSend.START -> BlockedUndo.STOP
            lastSend == WatchSend.STOP && wasBlinking -> BlockedUndo.RESTART
            else -> BlockedUndo.NONE
        }

        /**
         * 명령 JSON(`{"cmd":"approach",...}`)에서 명령 이름만 꺼낸다. 형식이 틀리면 null.
         * 음성 명령처럼 [CarCommand]가 아니라 JSON으로만 있는 명령에 쓴다.
         */
        fun wireCmdOf(commandJson: String): String? =
            runCatching { Json.parseFlat(commandJson)["cmd"] as? String }.getOrNull()
    }
}
