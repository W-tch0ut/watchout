// 감지 서비스의 낙상 흐름 (메인 스레드). 판단은 FallCoordinator(:gesture, #215)가 하고, 여기서는 그 결과를 실행한다:
// 진동, 낙상 알림, 화면 켜기·앱 앞으로 가져오기, 폰에 보내기(다시 보내기·실패 알림), 화면 상태(WatchState.fall) (#45, #138, #141).
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import com.watchout.gesture.FallCoordinator
import com.watchout.gesture.FallCoordinator.Effect
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.WatchLink
import com.watchout.wear.MainActivity

/**
 * 센서 스레드가 낙상 흐름을 볼 때 쓰는 창 (#215). 전에는 센서 스레드가 메인 전용 화면 상태를 직접 읽었다.
 * 값은 메인 스레드가 바꾸고(@Volatile), 센서 스레드는 읽기만 한다.
 */
interface FallGate {
    /** "괜찮으세요?"를 묻는 중 (손목 두 번 돌리기를 본다) */
    val asking: Boolean

    /** 낙상 흐름이 진행 중 (묻는 중·보내는 중·확인하러 가는 중, 제스처 비교를 쉰다). 결과 화면만 떠 있으면 false (#259) */
    val busy: Boolean
}

/**
 * 감지 서비스의 낙상 쪽 ([WatchOutService]). 모두 메인 스레드에서 부른다.
 *
 * 무엇을 할지는 [FallCoordinator]가 정한다 (순수 Kotlin, PC 테스트). 여기서는 사건을 넘기고, 돌려받은 [Effect]를 실행한다.
 * - 시간: 카운트다운·"방금 불렀나"는 [SystemClock.elapsedRealtime] (벽시계가 뛰어도 10초가 10초). 메시지 `ts`만 벽시계.
 * - 폰에 보내기: [PhoneLink.sendReliably]로 몇 번 다시 보내 보고, 끝내 못 보내면 "폰에 못 보냈어요"를 띄운다 (#215).
 *
 * 화면 (#138): 진동만 오고 화면(또는 시계 화면)만 보이던 문제.
 * - 알림(전체 화면 팝업)을 **먼저** 올리고, 잠시 뒤 꺼진 화면을 켠다([wakeScreen]). 화면을 먼저 켜면
 *   시스템이 "사용 중"으로 보고 팝업 대신 알림으로만 띄운다 (2026-12-03 워치 로그로 확인).
 * - 물어보는 동안 화면이 켜질 때마다 앱을 앞으로 가져온다([bringToFront]). 손바닥으로 덮으면 워치가 앱을 뒤로 보내고
 *   시계 화면으로 돌아가기 때문이다. 이것은 "다른 앱 위에 표시" 권한이 있어야 된다([canBringToFront]).
 */
class FallFlow(private val context: Context, private val notifications: ServiceNotifications) : FallGate {

    // ── 상태 ──

    private val main = Handler(Looper.getMainLooper())
    private val coordinator = FallCoordinator()

    @Volatile
    override var asking = false
        private set

    @Volatile
    override var busy = false
        private set

    private fun now() = SystemClock.elapsedRealtime()

    // ── 사건 (WatchOutService가 부른다) ──

    /** 낙상 의심 → "괜찮으세요?" 10초 카운트다운 */
    fun trigger(impactG: Float, source: String) = run(coordinator.onFallSuspected(now(), impactG, source))

    /** "괜찮아요": 카운트다운 중이면 취소, 확인 중·결과 화면이면 닫기 (로봇카 확인은 계속된다) */
    fun cancel() = run(coordinator.onCancel(now()))

    /** "괜찮으세요?"를 묻는 동안 손목을 빠르게 두 번 돌렸다 (#141): 취소 + 로봇카가 조용히 한 번 보러 온다 */
    fun dismissByTwist() = run(coordinator.onTwist(now()))

    /** "보러 오기" 감지([JoltDetector], #141) → 로봇카가 묻지 않고 조용히 와서 카메라로 확인한다 */
    fun lookIn(jolt: JoltDetector.Jolt) = run(coordinator.onJolt(now(), jolt))

    /** 갤럭시 워치가 넘어짐을 감지한 즉시 → 로봇카가 바로 보러 온다 */
    fun samsungCheckIn() = run(coordinator.onSamsungCheck(now()))

    /** 갤럭시 낙상 감지에 30초간 응답이 없었다 → 묻지 않고 바로 로봇카 확인을 요청한다 */
    fun sendSamsungFall() = run(coordinator.onSamsungFall(now()))

    /** 로봇카의 낙상 확인 결과 (폰이 전달). 폰이 로봇카에 전달하지 못했다는 답(`delivered:false`)도 여기로 온다 */
    fun showResult(json: String) = run(coordinator.onResult(now(), json))

    /**
     * 서비스는 그대로 돌면서(로봇카 연결 때문에 제스처는 계속) 낙상 감지만 껐을 때 (#259).
     * 묻는 중이었으면 화면과 알림을 정리하고 보내지 않는다. 확인 중·결과 화면은 그대로 둔다.
     */
    fun detectionOff() = run(coordinator.onDetectionOff())

    /**
     * 서비스가 끝날 때(감지를 끔). 묻는 중이었으면 화면과 알림을 정리하고 보내지 않는다 (#138).
     * 예약한 일(카운트다운 틱, 화면 닫기)도 지운다. 보내는 중인 메시지의 결과는 더 보지 않는다.
     */
    fun release() {
        released = true
        effects(coordinator.release())
        publish()
        main.removeCallbacksAndMessages(null)
        watchScreenOn(false)
    }

    // ── 할 일 실행 ──

    private var released = false

    private fun run(effects: List<Effect>) {
        if (released) return
        effects(effects)
        publish()
        main.removeCallbacks(tick)
        coordinator.msUntilTick(now())?.let { main.postDelayed(tick, it) }
    }

    private fun effects(list: List<Effect>) = list.forEach(::apply)

    /** 화면 상태와 센서 스레드용 값을 맞춘다 */
    private fun publish() {
        WatchState.fall = coordinator.screen
        asking = coordinator.asking
        busy = coordinator.busy
    }

    private val tick = Runnable { run(coordinator.tick(now())) }

    private fun apply(e: Effect) {
        when (e) {
            Effect.StartAsking -> {
                Haptics.pulse(context, FallCoordinator.START_BUZZ_PATTERN)
                // 순서가 중요하다: 팝업 알림 → 앱 앞으로 → (잠시 뒤) 화면 켜기
                notifications.notifyFall(
                    FallCoordinator.ASK_MESSAGE,
                    "10초 안에 '괜찮아요'를 누르거나 손목을 두 번 돌리지 않으면 로봇카가 확인하러 갑니다",
                    withCancel = true,
                )
                bringToFront()
                watchScreenOn(true)
                main.postDelayed({ if (coordinator.asking) wakeScreen() }, WAKE_DELAY_MS)
            }
            Effect.CountdownBuzz -> Haptics.pulse(context, longArrayOf(0, 200))
            is Effect.StopAsking -> {
                watchScreenOn(false)
                if (e.stopVibration) Haptics.stop(context)
            }
            Effect.TwistBuzz -> Haptics.pulse(context, longArrayOf(0, 80))
            is Effect.Send -> PhoneLink.sendReliably(context, WatchLink.MSG_FALL, e.json) { ok ->
                run(coordinator.onSendResult(now(), e.ts, ok))
            }
            is Effect.Notify -> notifications.notifyFall(e.title, e.text, withCancel = false)
            Effect.CancelNotification -> notifications.cancelFall()
            Effect.WakeScreen -> wakeScreen()
            Effect.FailBuzz -> Haptics.pulse(context, longArrayOf(0, 300, 150, 300, 150, 300, 150, 800))
            is Effect.Log -> WatchState.log(e.text)
        }
    }

    // ── 화면 켜기·앱 앞으로 가져오기 (#138) ──

    /**
     * 앱(낙상 화면)을 앞으로 가져온다. 백그라운드에서 화면을 여는 것은 안드로이드가 막는데,
     * "다른 앱 위에 표시"가 허용된 앱은 예외다. 허용이 없으면 아무것도 안 한다 (전체 화면 알림에 맡긴다).
     */
    private fun bringToFront() {
        if (!canBringToFront(context)) return
        runCatching {
            context.startActivity(
                Intent(context, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT),
            )
        }
    }

    /** 물어보는 동안 화면이 켜지면(손목을 들거나 화면이 다시 켜짐) 앱을 다시 앞으로 */
    private val screenOn = object : BroadcastReceiver() {
        override fun onReceive(c: Context, intent: Intent) {
            if (coordinator.asking) bringToFront()
        }
    }
    private var watchingScreen = false

    private fun watchScreenOn(on: Boolean) {
        if (on == watchingScreen) return
        watchingScreen = on
        if (on) ScreenEvents.register(context, screenOn, Intent.ACTION_SCREEN_ON) else ScreenEvents.unregister(context, screenOn)
    }

    /**
     * 꺼진 워치 화면을 켠다 (#138). 알림의 전체 화면 팝업만으로는 화면이 꺼져 있을 때 진동만 오고 안 보이는 일이 있었다.
     * 화면을 켜는 wake lock은 오래된(deprecated) 방법이지만 Wear OS에서 지금도 확실히 동작한다. [SCREEN_ON_MS] 뒤 저절로 풀린다.
     */
    @Suppress("DEPRECATION")
    private fun wakeScreen() {
        runCatching {
            context.getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "watchout:fall")
                .acquire(SCREEN_ON_MS)
        }
    }

    companion object {
        /** 낙상 의심·확정 때 화면을 켜 두는 시간. 10초 카운트다운 + 여유 */
        private const val SCREEN_ON_MS = 15_000L

        /** 알림을 올린 뒤 화면을 켜기까지 기다리는 시간. 전체 화면 팝업이 먼저 앱을 열 틈 */
        private const val WAKE_DELAY_MS = 1_000L

        /** "다른 앱 위에 표시"가 허용됐나. 허용돼야 꺼진·시계 화면에서 "괜찮으세요?"를 확실히 앞으로 가져온다 */
        fun canBringToFront(context: Context): Boolean = Settings.canDrawOverlays(context)
    }
}
