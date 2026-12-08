// 워치·폰 빛 신호(#102)의 시간 계산: 지금 밝아야 하나 어두워야 하나, 언제 끝나나.
// 화면 그리기는 워치(wear Beacon)·폰(mobile PhoneBeacon)이 하고, 여기는 순수 계산이라 PC에서 테스트한다.
// 로봇카 도착하면 끄기(#105), 폰에서 보낸 명령으로 켜고 끄기(#125), 시간으로 안 끄기(#157·#172).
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
 * - 워치·폰 앱은 **시간으로 끄지 않는다** ([NO_TIMEOUT_MS], 폰 #157 · 워치 #172). 꺼지는 때는 화면 누름,
 *   로봇카 도착([onCarState]), 다른 명령뿐이다. 기본값 [MAX_DURATION_MS](20초)는 시간 끝을 시험할 때 쓴다.
 * - 깜빡임은 **1초에 3번을 넘지 않는다** ([MAX_FLASHES_PER_SECOND]). 빠른 깜빡임은 광과민성 발작을 일으킬 수 있다.
 *   그래서 이보다 빠른 값은 만들 때 막는다.
 *
 * 쓰는 법: [start] → 화면이 [tick]을 불러 지금 밝기를 받고, [msUntilChange] 뒤에 다시 부른다 → [stop] 또는 로봇카 도착.
 * 로봇카 상태가 바뀔 때마다 [onCarState]를 부르면, 로봇카가 도착(멈춤)했을 때 저절로 꺼진다 (#105).
 */
class BeaconBlinker(
    val halfPeriodMs: Long = HALF_PERIOD_MS,
    val maxDurationMs: Long = MAX_DURATION_MS,
) {
    init {
        // 켜짐+꺼짐 한 번이 1초에 3번을 넘으면 안 된다 → 한 번(2 × halfPeriod)이 1000/3ms 이상
        require(2 * halfPeriodMs * MAX_FLASHES_PER_SECOND >= 1000) {
            "깜빡임이 너무 빨라요 (1초에 ${MAX_FLASHES_PER_SECOND}번 이하로)"
        }
        require(maxDurationMs > 0) { "maxDurationMs must be positive" }
    }

    enum class Light { OFF, BRIGHT, DARK }

    // ── 상태 ──

    /** 깜빡이는 중인가 (시간이 끝났거나 멈췄으면 false) */
    var active = false
        private set
    private var startedMs = 0L

    /** 깜빡이기 시작한 뒤 로봇카가 한 번이라도 움직였나 ([onCarState]) */
    private var carMoved = false

    // ── 켜기·끄기 ──

    /** 깜빡임을 (다시) 시작한다. 깜빡이는 중에 다시 부르면 처음부터 다시 센다 ("이리 와"를 또 보냈을 때) */
    fun start(nowMs: Long) {
        active = true
        startedMs = nowMs
        carMoved = false
    }

    /**
     * 로봇카 상태(`status`의 `state`: idle·moving·arrived·stopped·checking 등)를 받았다. 이걸로 빛을 껐으면 true (#105).
     *
     * 규칙: 깜빡이기 시작한 뒤 로봇카가 **일하는 상태(moving 등)를 한 번이라도 보였다가 서 있는 상태로 돌아오면**
     * 도착(arrived)한 것, 또는 장애물(stopped)·시간 끝(idle)으로 멈춘 것으로 보고 끈다.
     * 어느 쪽이든 차가 섰으니 더 찾을 빛이 필요 없다.
     * - "서 있는 상태"는 [CarProtocol.isCarFree]와 같은 목록을 쓴다 (idle·arrived·stopped·not_found 등).
     *   목록을 따로 두면 로봇카에 새 상태가 생길 때 한쪽만 고치게 되기 때문이다.
     * - 시작 직후의 서 있는 상태는 무시한다. "이리 와"가 아직 로봇카에 닿기 전이라 출발 전(또는 지난번 도착) 상태이기 때문이다.
     * - 로봇카 상태를 모르면(null, 옛 폰 앱) 아무것도 하지 않는다 → 시간 끝([maxDurationMs])이나 화면 누름으로만 꺼진다.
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

    /** 멈춘다. 깜빡이고 있었으면 true */
    fun stop(): Boolean {
        val was = active
        active = false
        return was
    }

    // ── 화면이 부르는 시간 계산 ──

    /**
     * 지금 화면 밝기. 최대 시간이 지났으면 여기서 멈추고 [Light.OFF]를 준다.
     * 시작 순간은 밝게 시작한다 (0 ~ halfPeriod: 밝음, halfPeriod ~ 2×halfPeriod: 어두움, …).
     */
    fun tick(nowMs: Long): Light {
        if (!active) return Light.OFF
        val elapsed = (nowMs - startedMs).coerceAtLeast(0)
        if (elapsed >= maxDurationMs) {
            active = false
            return Light.OFF
        }
        return if ((elapsed / halfPeriodMs) % 2 == 0L) Light.BRIGHT else Light.DARK
    }

    /** 다음에 밝기가 바뀌는(또는 시간이 끝나는) 때까지 남은 시간(ms). 깜빡이지 않으면 null */
    fun msUntilChange(nowMs: Long): Long? {
        if (!active) return null
        val elapsed = (nowMs - startedMs).coerceAtLeast(0)
        if (elapsed >= maxDurationMs) return 0
        val nextFlip = (elapsed / halfPeriodMs + 1) * halfPeriodMs
        return minOf(nextFlip, maxDurationMs) - elapsed
    }

    /** 남은 시간(초, 올림). 깜빡이지 않으면 0 */
    fun secondsLeft(nowMs: Long): Int {
        if (!active) return 0
        val left = maxDurationMs - (nowMs - startedMs).coerceAtLeast(0)
        // 끝나는 시간 없음([NO_TIMEOUT_MS])이면 초가 Int보다 커서, Long으로 센 뒤 Int 범위로 자른다 (#172)
        return ((left + 999) / 1000).coerceIn(0L, Int.MAX_VALUE.toLong()).toInt()
    }

    companion object {
        // ── 빛 신호 규격 (CLAUDE.md "워치 빛 신호") ──

        /** 흰 화면·검은 화면 한 번의 길이. 1초에 2번 깜빡인다 */
        const val HALF_PERIOD_MS = 250L

        const val MAX_DURATION_MS = 20_000L

        /**
         * "끝나는 시간 없음". 워치(#172)·폰(#157) 앱이 [maxDurationMs]로 넘겨서, 로봇카가 빛을 찾는 데 오래 걸려도 계속 깜빡이게 한다.
         * 이 클래스는 끝나는 시간을 꼭 받으므로 사실상 오지 않는 아주 먼 시간(약 7천만 년)을 준다.
         * [Long.MAX_VALUE] 그대로 주면 남은 시간 계산(시작 시각 + 이 값)에서 넘칠 수 있어 4로 나눈다.
         */
        const val NO_TIMEOUT_MS = Long.MAX_VALUE / 4

        /** 광과민성 발작을 막는 상한. 이보다 빠른 깜빡임은 [BeaconBlinker]를 만들 때 막는다 */
        const val MAX_FLASHES_PER_SECOND = 3

        /** 예전 "빛 신호 테스트" 시간(60초). 지금 앱은 [NO_TIMEOUT_MS]를 쓰고, 테스트에서 "아주 오래 지나도"를 셀 때만 쓴다 */
        const val TEST_DURATION_MS = 60_000L

        // ── 어떤 명령이 빛을 켜고 끄나 ──

        /** 이 명령을 보낼 때 빛 신호를 켜나? 로봇카가 사용자를 찾아와야 하는 "이리 와"만 켠다 */
        fun startsFor(wireCmd: String?): Boolean = wireCmd == "approach"

        /**
         * 깜빡이는 중에 이 명령을 보내면 빛을 끄나? "이리 와"가 아닌 다른 명령(멈춰, 돌기 등)을 보냈다는 건
         * 사용자가 차를 직접 움직이겠다는 뜻이라 찾기를 그만둔다.
         */
        fun stopsFor(wireCmd: String?): Boolean = wireCmd != null && !startsFor(wireCmd)

        /**
         * 명령 JSON(`{"cmd":"approach",...}`)에서 명령 이름만 꺼낸다. 형식이 틀리면 null.
         * 음성 명령처럼 [CarCommand]가 아니라 JSON으로만 있는 명령에 쓴다.
         */
        fun wireCmdOf(commandJson: String): String? =
            runCatching { Json.parseFlat(commandJson)["cmd"] as? String }.getOrNull()
    }
}
