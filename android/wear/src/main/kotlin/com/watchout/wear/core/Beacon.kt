// 워치 빛 신호 (#102): "이리 와"를 보내면 화면을 흰/검 250ms로 깜빡여 로봇카(팔 카메라)가 사용자를 찾게 한다.
// 깜빡임 시각은 BeaconBlinker(:gesture)가 계산하고, 여기서는 WatchState.beacon을 바꾸고 앱 여는 알림·화면 켜 두기를 관리한다.
// 로봇카 도착(#105)·화면 누름·다른 명령·로봇카 연결 끊김·사용자가 화면 끄기(#242)로 꺼진다. 시간으로는 꺼지지 않는다 (#172).
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import com.watchout.gesture.BeaconBlinker
import com.watchout.gesture.LinkState

/**
 * 워치 빛 신호 (#102). "이리 와"를 보내면 워치 화면을 깜빡여서 로봇카(팔 카메라)가 사용자를 찾게 한다.
 *
 * 언제 깜빡일지(밝음/어두움)는 [BeaconBlinker]가 계산하고, 여기서는
 * 그 시각마다 [WatchState.beacon]을 바꾼다. 화면([com.watchout.wear.ui.BeaconOverlay])은 그 값을 그리기만 한다.
 *
 * - **로봇카에 연결돼 있을 때만 켠다** (#242, [onWatchCommand]). 워치가 보낸 "이리 와"라도 폰이 알려 준 로봇카 연결이
 *   "연결됨"이 아니면 명령은 보내되 깜빡이지 않는다. 폰이 보낸 빛 알림([onPhoneCommand])은 폰이 실제로 보낸 뒤라 그대로 켠다.
 * - **시간으로 꺼지지 않는다** (#172, 폰 #157과 같음). 로봇카가 빛을 찾는 데 오래 걸려도 계속 깜빡인다.
 * - 꺼지는 때: 로봇카가 도착함(움직였다가 멈춤, [onCarLink], #105), 화면을 누름,
 *   "이리 와"가 아닌 다른 명령(멈춰 등)을 보냄, 폰이 로봇카 연결을 끊음(바로) 또는 연결이 끊긴 채
 *   [BeaconBlinker.LINK_LOST_GRACE_MS]가 지남(#215·#242), 사용자가 옆 버튼 등으로 화면을 끔(#242, 로봇카에 `stop`은 안 보냄).
 *   빛 신호 테스트도 폰처럼 로봇카가 다가오면 꺼진다. 테스트는 로봇카 연결과 상관없다.
 * - 앱 화면이 꺼져 있으면 알림(전체 화면)으로 앱을 띄운다. 빛은 앱 화면 위에서만 보이기 때문이다.
 *   알림은 빛이 꺼질 때 함께 지운다.
 * - 깜빡이는 동안 손목을 움직여도 화면이 어두워지지 않게 밝은 화면 wakelock을 쥔다 ([holdScreen]).
 *   화면을 **깨우는** 것은 켤 때 한 번뿐이다. 이어 쥘 때 깨우면 사용자가 끈 화면이 다시 켜졌다 (#242).
 * - 모든 상태 변경은 화면 스레드에서 한다 ([WatchState] 규칙). 그래서 공개 함수는 [main]으로 넘겨서 처리한다.
 */
object Beacon {
    private val main = Handler(Looper.getMainLooper())
    private var blinker = newBlinker()
    private var test = false

    /** 화면 켜 두기([holdScreen])에 쓰는 앱 context. 처음 켤 때 받아 둔다 */
    private var appContext: Context? = null

    // 워치 명령이 빛을 어떻게 바꿨나: 폰이 그 명령을 막으면 되돌린다 (#300, [onPhoneBlocked])
    private var lastSend: BeaconBlinker.WatchSend? = null
    private var lastCmd: String? = null
    private var lastWasBlinking = false
    private var lastAtMs = 0L

    // ── 켜기·끄기 ──

    /**
     * 워치(제스처·버튼·음성, [PhoneCommands])가 명령을 보냈을 때 부른다 (#242).
     * "이리 와"는 로봇카에 연결돼 있을 때만 켜고, 아니면 긴 진동 한 번(제스처 알아들음 진동과 다르게)과 기록만 남긴다. 다른 명령이면 끈다.
     * 연결 상태는 폰이 알려 준 [WatchState.connection]이다 (아직 모르면 OFF로 본다).
     * 가져와·물어와는 폰이 알려 준 로봇카가 주인 앞([WatchState.carAtOwner])이면 켜지 않는다 (#297).
     */
    fun onWatchCommand(context: Context, wireCmd: String?) {
        val app = context.applicationContext
        main.post {
            val connected = WatchState.connection == WatchState.Connection.CONNECTED
            val blinking = blinker.active && !test
            val send = BeaconBlinker.forWatchCommand(wireCmd, connected, blinking, WatchState.carAtOwner)
            lastSend = send
            lastCmd = wireCmd
            lastWasBlinking = blinking
            lastAtMs = System.currentTimeMillis()
            when (send) {
                BeaconBlinker.WatchSend.START -> start(app, test = false)
                BeaconBlinker.WatchSend.STOP -> stop(app)
                BeaconBlinker.WatchSend.NOT_CONNECTED -> {
                    Haptics.pulse(app, longArrayOf(0, 300))
                    WatchState.log("💡 로봇카에 연결되어 있지 않아 빛 신호를 켜지 않았어요")
                }
                // 이미 깜빡이는 중: 처음부터 다시 세지 않는다 (#300)
                BeaconBlinker.WatchSend.KEEP, BeaconBlinker.WatchSend.NONE -> Unit
                // 로봇카가 이미 주인 앞: 사람을 다시 찾지 않으니 깜빡이지 않는다 (#297, 2026-12-16 사용자 결정)
                BeaconBlinker.WatchSend.AT_OWNER -> WatchState.log("💡 로봇카가 이미 앞에 있어 빛 신호를 켜지 않았어요")
            }
        }
    }

    /**
     * 폰이 로봇카에 명령을 보냈다고 알려 왔다 ([com.watchout.gesture.WatchLink.MSG_BEACON], #125).
     * 폰은 "이리 와"를 로봇카에 실제로 보냈을 때만 알리므로 연결 상태를 다시 보지 않고 켠다. 다른 명령이면 끈다.
     */
    fun onPhoneCommand(context: Context, wireCmd: String?) {
        val app = context.applicationContext
        main.post {
            when {
                // 이미 깜빡이는 중이면 처음부터 다시 세지 않는다 (#300)
                BeaconBlinker.startsFor(wireCmd) -> if (!(blinker.active && !test)) start(app, test = false)
                BeaconBlinker.stopsFor(wireCmd) -> stop(app)
            }
        }
    }

    /**
     * 폰이 워치 명령 [wireCmd]를 로봇카로 보내지 않았다 ([com.watchout.gesture.WatchLink.MSG_CMD_BLOCKED], #300).
     * 보내면서 먼저 바꾼 빛을 되돌린다 ([BeaconBlinker.undoForBlocked]): 켰으면 끄고, 깜빡이던 것을 껐으면 다시 켠다.
     */
    fun onPhoneBlocked(context: Context, wireCmd: String) {
        val app = context.applicationContext
        main.post {
            val since = System.currentTimeMillis() - lastAtMs
            when (BeaconBlinker.undoForBlocked(lastSend, lastCmd, lastWasBlinking, wireCmd, since)) {
                BeaconBlinker.BlockedUndo.STOP -> if (blinker.stop()) {
                    PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                    finish("💡 로봇카로 안 보내져 빛 신호 끔")
                }
                BeaconBlinker.BlockedUndo.RESTART -> if (!blinker.active) start(app, test = false)
                BeaconBlinker.BlockedUndo.NONE -> Unit
            }
            lastSend = null // 한 번만 되돌린다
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
            wakeScreen(app) // 켤 때 한 번만 화면을 깨운다 (#242)
            listenScreenOff(app)
            Haptics.pulse(app, longArrayOf(0, 80))
            WatchState.log(if (test) "💡 빛 신호 테스트 시작" else "💡 빛 신호 켬 (로봇카가 찾는 중)")
            if (!test) {
                // 앱 화면이 꺼져 있거나 다른 앱이 떠 있으면 빛이 안 보인다 → 앱을 앞으로 띄운다.
                // 시간으로 사라지지 않고, 빛이 꺼질 때(onCarLink·stop·화면 끄기) 지운다 (#172)
                PhoneLink.notify(
                    app, Notifications.ID_BEACON, "로봇카가 찾는 중", "화면을 로봇카 쪽으로 보여 주세요",
                    fullScreen = true,
                )
            }
            tick.run()
        }
    }

    /**
     * 폰이 알려준 로봇카 연결([link])과 로봇카 상태(`car_state`)를 받았다.
     * - 로봇카가 움직였다가 멈추면(도착) 빛을 끈다 (#105). 빛 신호 테스트도 끈다 (#172, 폰 #157과 같음).
     * - 폰이 연결을 끊으면(OFF) 바로, 끊긴 채(연결 중·끊김) [BeaconBlinker.LINK_LOST_GRACE_MS]가 지나면 끈다 (#215·#242).
     *   로봇카가 빛을 찾으러 올 수 없거나, 와도 도착 소식을 못 받아 영영 안 꺼지기 때문이다. 테스트는 연결과 상관없다.
     */
    fun onCarLink(context: Context, link: LinkState, carState: String?) {
        val app = context.applicationContext
        main.post {
            if (!test && blinker.onCarLink(link, System.currentTimeMillis())) {
                PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                finish("💡 로봇카 연결이 끊겨 빛 신호 끔")
                return@post
            }
            if (link == LinkState.OFF) return@post
            if (blinker.onCarState(carState)) {
                PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                Haptics.pulse(app, longArrayOf(0, 60, 80, 60))
                finish("🚗 로봇카가 와서 빛 신호 끔")
            }
        }
    }

    /**
     * 폰이 알려 준 로봇카 주인 앞 여부를 받았다 (#297). 깜빡이는 중에 주인 앞이 **되면** 끈다 (이리 와·가져와·물어와 모두).
     * 이미 주인 앞인 채로 켠 빛(이리 와)은 끄지 않는다: 차가 빛으로 주인을 다시 찾는 중이다 ([BeaconBlinker.onCarAtOwner]).
     */
    fun onCarAtOwner(context: Context, atOwner: Boolean, wasAtOwner: Boolean) {
        val app = context.applicationContext
        main.post {
            if (blinker.onCarAtOwner(atOwner, wasAtOwner)) {
                PhoneLink.cancelNotification(app, Notifications.ID_BEACON)
                Haptics.pulse(app, longArrayOf(0, 60, 80, 60))
                finish("🚗 로봇카가 주인 앞에 와서 빛 신호 끔")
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
            if (light == BeaconBlinker.Light.OFF) { // 시간으로 꺼지지 않으니 멈췄거나 연결이 오래 끊겼을 때만 온다
                appContext?.let { PhoneLink.cancelNotification(it, Notifications.ID_BEACON) }
                finish(if (blinker.stoppedByLinkLoss) "💡 로봇카 연결이 끊겨 빛 신호 끔" else "💡 빛 신호 끔")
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
     *
     * 이어 쥐는 잠금([holdLock])은 화면을 **깨우지 않는다** (#242). 전에는 이어 쥘 때마다 `ACQUIRE_CAUSES_WAKEUP`으로
     * 다시 쥐어서, 사용자가 옆 버튼으로 끈 화면이 30초마다 다시 켜졌다 (2026-12-10 실물, 6번).
     * 화면을 깨우는 잠금([wakeLock])은 켤 때 [wakeScreen]에서 잠깐만 쥔다.
     */
    private var holdLock: PowerManager.WakeLock? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var wakeHeldUntilMs = 0L

    @Suppress("DEPRECATION") // 밝은 화면 wakelock은 옛 방식이지만 앱 밖(화면 꺼짐·손목 내림)에서도 확실히 밝게 켜 둔다
    private fun holdScreen(context: Context, nowMs: Long) {
        if (nowMs < wakeHeldUntilMs - WAKE_HOLD_MS / 2) return // 아직 넉넉히 남음
        val lock = holdLock ?: context.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK, "watchout:beacon")
            .apply { setReferenceCounted(false) } // 여러 번 쥐어도 한 번 놓으면 풀리게
            .also { holdLock = it }
        runCatching { lock.acquire(WAKE_HOLD_MS) }
        wakeHeldUntilMs = nowMs + WAKE_HOLD_MS
    }

    /** 빛을 켤 때 꺼진 화면을 한 번 깨운다. 그 뒤 켜 두기는 [holdScreen]이 한다 */
    @Suppress("DEPRECATION")
    private fun wakeScreen(context: Context) {
        val lock = wakeLock ?: context.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "watchout:beacon-wake")
            .apply { setReferenceCounted(false) }
            .also { wakeLock = it }
        runCatching { lock.acquire(WAKE_UP_MS) }
    }

    private fun releaseScreen() {
        holdLock?.let { if (it.isHeld) runCatching { it.release() } }
        wakeLock?.let { if (it.isHeld) runCatching { it.release() } }
        wakeHeldUntilMs = 0L
    }

    /**
     * 깜빡이는 동안 사용자가 화면을 끄면(옆 버튼·손바닥으로 덮기) 빛을 끈다 (#242). 화면을 끈 건 "그만"이라는 뜻으로 본다.
     * 화면 누름과 달리 로봇카에 `stop`은 보내지 않는다: 화면을 끈 것만으로 오던 로봇카를 세우면 놀랄 수 있고,
     * 실수로 버튼이 눌렸을 수도 있다. 로봇카는 빛 없이도 사람을 찾아 다가간다(가장 가까운 사람).
     */
    private val screenOffReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, intent: Intent) {
            if (intent.action != Intent.ACTION_SCREEN_OFF) return
            main.post {
                if (blinker.onScreenOff()) {
                    appContext?.let { PhoneLink.cancelNotification(it, Notifications.ID_BEACON) }
                    finish("💡 화면을 꺼서 빛 신호 끔")
                }
            }
        }
    }
    private var screenOffRegistered = false

    private fun listenScreenOff(context: Context) {
        if (screenOffRegistered) return
        ScreenEvents.register(context, screenOffReceiver, Intent.ACTION_SCREEN_OFF)
        screenOffRegistered = true
    }

    private fun stopListeningScreenOff() {
        if (!screenOffRegistered) return
        appContext?.let { ScreenEvents.unregister(it, screenOffReceiver) }
        screenOffRegistered = false
    }

    private fun finish(message: String) {
        main.removeCallbacks(tick)
        releaseScreen()
        stopListeningScreenOff()
        if (WatchState.beacon == null) return
        WatchState.beacon = null
        WatchState.log(message)
    }

    /** 시간으로 꺼지지 않는 깜빡임 (#172, [BeaconBlinker]의 기본값) */
    private fun newBlinker() = BeaconBlinker()

    /** 밝은 화면 wakelock을 한 번에 쥐는 시간. 깜빡이는 동안 절반이 지나면 다시 쥔다 */
    private const val WAKE_HOLD_MS = 60_000L

    /** 켤 때 화면을 깨우는 잠금을 쥐는 시간. 그동안 [holdScreen]이 켜 두기를 넘겨받는다 */
    private const val WAKE_UP_MS = 3_000L
}
