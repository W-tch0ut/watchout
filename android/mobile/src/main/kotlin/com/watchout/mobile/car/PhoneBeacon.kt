// 워치가 없을 때 폰 화면으로 내는 빛 신호의 시간 계산 (#148·#153·#157).
// PhoneBeaconFrame(지금 그릴 한 장)과 PhoneBeacon(켜기·끄기·로봇카 도착 처리, 깜빡임 규격은 공용 BeaconBlinker).
package com.watchout.mobile.car

import com.watchout.gesture.BeaconBlinker
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 폰 빛 신호 화면이 지금 그릴 것. [bright]: 흰 화면인가, [msUntilChange]: 다음에 밝기가 바뀔 때까지(ms),
 * [test]: 개발자 모드 "빛 신호 테스트"인가 (#153, 로봇카에 명령을 보내지 않고 깜빡이기만)
 */
data class PhoneBeaconFrame(val bright: Boolean, val msUntilChange: Long, val test: Boolean = false)

/**
 * **폰 빛 신호** (#148). 워치가 없는 사용자가 폰에서 📣 이리 와를 보내면, 워치 대신 폰 화면을 깜빡여서
 * 로봇카(팔 카메라)가 사용자를 찾게 한다.
 *
 * 깜빡임 규격은 워치와 **똑같다** — 공용 [BeaconBlinker]를 그대로 쓰기 때문이다 (흰/검 250ms, 1초에 3번을 넘지 않음).
 * 폰이 워치와 다른 점:
 * - **언제 켜나**: 워치가 알림을 받았으면 워치가 깜빡이니 폰은 켜지 않는다 (빛이 두 개면 로봇카가 헷갈린다).
 * - **시간으로 꺼지지 않는다** (#157, 워치도 #172부터 같음): 로봇카가 빛을 찾는 데 오래 걸려도 계속 깜빡인다.
 *   꺼지는 때는 ① 화면을 누름 ② 로봇카가 움직였다가 섬(다가옴, #105와 같은 규칙) ③ 다른 명령(멈춰 등)을 보냄, 셋뿐이다.
 *
 * **빛 신호 테스트** ([startTest], #153): 로봇카에 명령을 보내지 않고 폰 화면만 깜빡인다.
 * 로봇카 빛 찾기를 시험할 때 쓴다. 이것도 시간으로 꺼지지 않고, 누르거나 로봇카가 다가오면 꺼진다.
 *
 * 이 클래스는 시간 계산만 한다. 화면(`PhoneBeaconOverlay`)이 [active]를 보고 떠서 [frame]을 불러 그린다.
 * 명령 보내기(통신 스레드)·로봇카 상태(MQTT 스레드)·화면(메인 스레드)이 함께 부르므로 함수마다 잠근다.
 *
 * @param now 지금 시각(ms). 테스트에서는 가짜 시계를 넣는다
 */
class PhoneBeacon(private val now: () -> Long = System::currentTimeMillis) {

    // ── 상태 ──

    private var blinker = newBlinker()

    /** 지금 깜빡임이 빛 신호 테스트인가 ([startTest]) */
    private var test = false
    private val _active = MutableStateFlow(false)

    /** 깜빡이는 중인가. true인 동안 폰 화면 맨 위에 빛 신호 화면이 뜬다 */
    val active: StateFlow<Boolean> = _active.asStateFlow()

    // ── 켜기 ──

    /**
     * 폰에서 명령을 보냈다. [wireCmd]는 명령 이름(`approach`·`stop` 등),
     * [watchGotIt]은 워치가 빛 신호 알림을 받았는가([WatchBridge.send]의 결과).
     * - "이리 와" + 워치 없음 → 켠다 (깜빡이는 중이면 처음부터 다시: 로봇카가 다시 출발하니 "움직였다가 섬"을 새로 본다)
     * - "이리 와" + 워치 있음 → 워치가 깜빡이니 폰은 꺼 둔다 (켜져 있었으면 끈다)
     * - 다른 명령 → 끈다 (사용자가 차를 직접 움직이겠다는 뜻)
     *
     * "이리 와"를 로봇카에 실제로 못 보냈으면 처음부터 여기 오지 않는다 ([com.watchout.gesture.WatchLink.beaconNotice]).
     * @return 이번에 켰으면 true
     */
    @Synchronized
    fun onCommandSent(wireCmd: String?, watchGotIt: Boolean): Boolean {
        if (BeaconBlinker.startsFor(wireCmd) && !watchGotIt) {
            begin(test = false)
            return true
        }
        if (BeaconBlinker.startsFor(wireCmd) || BeaconBlinker.stopsFor(wireCmd)) stop()
        return false
    }

    /**
     * 빛 신호 테스트를 (다시) 시작한다 (#153). 로봇카에 아무것도 보내지 않고 폰 화면만 깜빡인다.
     * 깜빡이는 중이면(이리 와 포함) 테스트로 바꾼다.
     */
    @Synchronized
    fun startTest() = begin(test = true)

    private fun begin(test: Boolean) {
        blinker = newBlinker()
        blinker.start(now())
        this.test = test
        _active.value = true
    }

    // ── 끄기 ──

    /**
     * 로봇카 `status`의 `state`를 받았다. 움직였다가 서면(다가옴) 끈다. 이걸로 껐으면 true.
     * 빛 신호 테스트도 같다 (#157): 로봇카가 빛을 찾아 다가와 섰으면 더 깜빡일 필요가 없다.
     */
    @Synchronized
    fun onCarState(state: String?): Boolean {
        if (!blinker.onCarState(state)) return false
        _active.value = false
        return true
    }

    /** 끈다 (화면을 누름, 다른 명령). 깜빡이고 있었으면 true */
    @Synchronized
    fun stop(): Boolean {
        val was = blinker.stop()
        _active.value = false
        return was
    }

    // ── 화면이 그릴 것 ──

    /** 지금 그릴 화면. 꺼졌으면 null (그리고 [active]도 false가 된다) */
    @Synchronized
    fun frame(): PhoneBeaconFrame? {
        val t = now()
        val light = blinker.tick(t)
        if (light == BeaconBlinker.Light.OFF) {
            _active.value = false
            return null
        }
        return PhoneBeaconFrame(
            bright = light == BeaconBlinker.Light.BRIGHT,
            msUntilChange = blinker.msUntilChange(t) ?: 0,
            test = test,
        )
    }

    companion object {
        /** 앱 전체가 함께 쓰는 하나 ([PhoneCarCommands]가 켜고, [CarConnectionService]가 차 상태를 넘기고, 화면이 그린다) */
        val shared = PhoneBeacon()

        /** "끝나는 시간 없음" (#157). 워치와 같은 값을 쓰도록 공용 [BeaconBlinker.NO_TIMEOUT_MS]로 옮겼다 (#172) */
        private fun newBlinker() = BeaconBlinker(maxDurationMs = BeaconBlinker.NO_TIMEOUT_MS)
    }
}
