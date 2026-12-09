// 워치 빛 신호 (#102): "이리 와"를 보내면 화면을 흰/검 250ms로 깜빡여 로봇카(팔 카메라)가 사용자를 찾게 한다.
// 깜빡임 시각은 BeaconBlinker(:gesture)가 계산하고, 여기서는 WatchState.beacon을 바꾸고 앱 여는 알림을 관리한다.
// 로봇카 도착(#105)·화면 누름·다른 명령으로 꺼진다. 시간으로는 꺼지지 않는다 (#172).
package com.watchout.wear.core

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import com.watchout.gesture.BeaconBlinker

/**
 * 워치 빛 신호 (#102). "이리 와"를 보내면 워치 화면을 깜빡여서 로봇카(팔 카메라)가 사용자를 찾게 한다.
 *
 * 언제 깜빡일지(밝음/어두움)는 [BeaconBlinker]가 계산하고, 여기서는
 * 그 시각마다 [WatchState.beacon]을 바꾼다. 화면([com.watchout.wear.ui.BeaconOverlay])은 그 값을 그리기만 한다.
 *
 * - **시간으로 꺼지지 않는다** (#172, 폰 #157과 같음). 로봇카가 빛을 찾는 데 오래 걸려도 계속 깜빡인다.
 * - 꺼지는 때: 로봇카가 도착함(움직였다가 멈춤, [onCarState], #105), 화면을 누름,
 *   "이리 와"가 아닌 다른 명령(멈춰 등)을 보냄, 폰이 로봇카 연결을 끊음([PhoneLink.applyStatus], #215).
 *   빛 신호 테스트도 폰처럼 로봇카가 다가오면 꺼진다.
 * - 앱 화면이 꺼져 있으면 알림(전체 화면)으로 앱을 띄운다. 빛은 앱 화면 위에서만 보이기 때문이다.
 *   알림은 빛이 꺼질 때(도착·누름·다른 명령) 함께 지운다.
 * - 깜빡이는 동안 손목을 움직여도 화면이 어두워지지 않게 밝은 화면 wakelock을 쥔다 ([holdScreen]).
 * - 모든 상태 변경은 화면 스레드에서 한다 ([WatchState] 규칙). 그래서 공개 함수는 [main]으로 넘겨서 처리한다.
 */
object Beacon {
    private val main = Handler(Looper.getMainLooper())
    private var blinker = newBlinker()
    private var test = false

    /** 화면 켜 두기([holdScreen])에 쓰는 앱 context. 처음 켤 때 받아 둔다 */
    private var appContext: Context? = null

    // ── 켜기·끄기 ──

    /**
     * 명령을 보냈을 때 부른다. "이리 와"면 켜고, 다른 명령이면 끈다.
     * 워치가 보낸 명령([PhoneCommands])과 폰이 보낸 명령([com.watchout.gesture.WatchLink.MSG_BEACON], #125) 둘 다 여기로 온다.
     */
    fun onCommandSent(context: Context, wireCmd: String?) {
        when {
            BeaconBlinker.startsFor(wireCmd) -> start(context, test = false)
            BeaconBlinker.stopsFor(wireCmd) -> stop(context)
        }
    }

    /** 깜빡임을 (다시) 시작한다. [test]면 개발자 모드 실험용 (로봇카에 명령을 보내지 않고 깜빡이기만) */
    fun start(context: Context, test: Boolean) {
        val app = context.applicationContext
        main.post {
            main.removeCallbacks(tick)
            appContext = app
            blinker = newBlinker()
            this.test = test
            blinker.start(System.currentTimeMillis())
            Haptics.pulse(app, longArrayOf(0, 80))
            WatchState.log(if (test) "💡 빛 신호 테스트 시작" else "💡 빛 신호 켬 (로봇카가 찾는 중)")
            if (!test) {
                // 앱 화면이 꺼져 있거나 다른 앱이 떠 있으면 빛이 안 보인다 → 앱을 앞으로 띄운다.
                // 시간으로 사라지지 않고, 빛이 꺼질 때(onCarState·stop) 지운다 (#172)
                PhoneLink.notify(
                    app, Notifications.ID_BEACON, "로봇카가 찾는 중", "화면을 로봇카 쪽으로 보여 주세요",
                    fullScreen = true,
                )
            }
            tick.run()
        }
    }

    /**
     * 폰이 알려준 로봇카 상태(`car_state`)를 받았다 (#105). 로봇카가 움직였다가 멈추면(도착) 빛을 끈다.
     * 빛 신호 테스트도 끈다 (#172, 폰 #157과 같음). 시간으로 꺼지지 않으니 로봇카가 다가왔으면 끝내야 한다.
     */
    fun onCarState(context: Context, carState: String?) {
        val app = context.applicationContext
        main.post {
            if (blinker.onCarState(carState)) {
                PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                Haptics.pulse(app, longArrayOf(0, 60, 80, 60))
                finish("🚗 로봇카가 와서 빛 신호 끔")
            }
        }
    }

    /** 깜빡임을 멈춘다 (화면을 누르거나 다른 명령을 보냈을 때, 폰이 로봇카 연결을 끊었을 때) */
    fun stop(context: Context) {
        val app = context.applicationContext
        main.post {
            if (blinker.stop()) {
                PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                finish("💡 빛 신호 끔")
            }
        }
    }

    // ── 내부 도움 함수 ──

    /** 밝기가 바뀌는 시각마다 한 번씩 돈다 (250ms마다) */
    private val tick = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            val light = blinker.tick(now)
            if (light == BeaconBlinker.Light.OFF) { // 시간으로 꺼지지 않으니 멈춘 뒤에만 온다
                finish("💡 빛 신호 끔")
                return
            }
            WatchState.beacon = BeaconUi(light == BeaconBlinker.Light.BRIGHT, test)
            appContext?.let { holdScreen(it, now) }
            blinker.msUntilChange(now)?.let { main.postDelayed(this, it.coerceAtLeast(1)) }
        }
    }

    /**
     * 깜빡이는 동안 화면을 **최대 밝기로 켜 둔다**. 창 설정(화면 켜짐 유지·최대 밝기)만으로는
     * 손목을 움직이거나 내리면 워치가 화면을 어둡게 하거나 꺼 버려서, 전원 쪽 잠금(밝은 화면 wakelock)도 같이 쥔다.
     * 시간 없이 쥐면 실수로 안 놓았을 때 배터리가 다 닳으니 [WAKE_HOLD_MS]만큼씩 쥐고 깜빡이는 동안 이어 붙인다.
     */
    private var wakeLock: PowerManager.WakeLock? = null
    private var wakeHeldUntilMs = 0L

    @Suppress("DEPRECATION") // 밝은 화면 wakelock은 옛 방식이지만 앱 밖(화면 꺼짐·손목 내림)에서도 확실히 밝게 켜 둔다
    private fun holdScreen(context: Context, nowMs: Long) {
        if (nowMs < wakeHeldUntilMs - WAKE_HOLD_MS / 2) return // 아직 넉넉히 남음
        val lock = wakeLock ?: context.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "watchout:beacon")
            .apply { setReferenceCounted(false) } // 여러 번 쥐어도 한 번 놓으면 풀리게
            .also { wakeLock = it }
        runCatching { lock.acquire(WAKE_HOLD_MS) }
        wakeHeldUntilMs = nowMs + WAKE_HOLD_MS
    }

    private fun releaseScreen() {
        wakeLock?.let { if (it.isHeld) runCatching { it.release() } }
        wakeHeldUntilMs = 0L
    }

    private fun finish(message: String) {
        main.removeCallbacks(tick)
        releaseScreen()
        if (WatchState.beacon == null) return
        WatchState.beacon = null
        WatchState.log(message)
    }

    /** 시간으로 꺼지지 않는 깜빡임 (#172, [BeaconBlinker]의 기본값) */
    private fun newBlinker() = BeaconBlinker()

    /** 밝은 화면 wakelock을 한 번에 쥐는 시간. 깜빡이는 동안 절반이 지나면 다시 쥔다 */
    private const val WAKE_HOLD_MS = 60_000L
}
