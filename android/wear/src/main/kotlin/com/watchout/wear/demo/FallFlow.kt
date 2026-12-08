// 감지 서비스의 낙상 흐름 (메인 스레드). "괜찮으세요?" 10초 카운트다운·취소(버튼·손목 두 번 돌리기),
// 보러 오기(source "check"), 갤럭시 낙상 감지, 로봇카 확인 결과 보여주기, 화면 켜기·앱 앞으로 가져오기 (#45, #138, #141).
package com.watchout.wear.demo

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallAlertTimer
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.WatchLink
import com.watchout.wear.MainActivity

/**
 * 감지 서비스의 낙상 쪽 ([WatchOutService]). 모두 메인 스레드에서 부른다.
 *
 * - 낙상 의심 → "괜찮으세요?" 10초 카운트다운([FallAlertTimer]). 취소가 없으면 폰에 낙상 의심을 보낸다
 *   (→ 로봇카가 카메라로 확인)
 * - "쿵!"·갤럭시 낙상 감지 → 로봇카가 바로 보러 온다 (source "check", 같은 넘어짐은 한 번만)
 * - 로봇카의 확인 결과(폰이 전달)를 화면·알림으로 보여준다
 *
 * 화면 (#138): 진동만 오고 화면(또는 시계 화면)만 보이던 문제.
 * - 알림(전체 화면 팝업)을 **먼저** 올리고, 잠시 뒤 꺼진 화면을 켠다([wakeScreen]). 화면을 먼저 켜면
 *   시스템이 "사용 중"으로 보고 팝업 대신 알림으로만 띄운다 (2026-12-03 워치 로그로 확인).
 * - 물어보는 동안 화면이 켜질 때마다 앱을 앞으로 가져온다([bringToFront]). 손바닥으로 덮으면 워치가 앱을 뒤로 보내고
 *   시계 화면으로 돌아가기 때문이다. 이것은 "다른 앱 위에 표시" 권한이 있어야 된다([canBringToFront]).
 * 화면은 저절로 닫히거나([SENT_TIMEOUT_MS], [RESULT_CLOSE_MS]) 버튼으로 닫을 수 있어서, 앱을 열어 지울 일이 없다.
 */
class FallFlow(private val context: Context, private val notifications: ServiceNotifications) {

    // ── 상태 ──

    private val main = Handler(Looper.getMainLooper())

    /** "쿵!" 보러 오기를 보낸 시각 (결과를 기다리는 중). 없으면 null */
    private var checkInAt: Long? = null
    private val fallTimer = FallAlertTimer()
    private var fallImpactG = 0f
    private var fallSource = ""

    // ── 낙상 의심 → "괜찮으세요?" ──

    /** 낙상 의심 → "괜찮으세요?" 10초 카운트다운 */
    fun trigger(impactG: Float, source: String) {
        if (DemoState.fall?.phase == FallUi.Phase.ASKING) return
        fallImpactG = impactG
        fallSource = source
        fallTimer.reset()
        fallTimer.start(System.currentTimeMillis())
        DemoState.fall = FallUi(FallUi.Phase.ASKING, 10, "괜찮으세요?")
        DemoState.log("⚠ 낙상 의심 (${"%.1f".format(impactG)}g)")
        Haptics.pulse(context, longArrayOf(0, 500, 300, 500, 300, 500))
        // 순서가 중요하다: 팝업 알림 → 앱 앞으로 → (잠시 뒤) 화면 켜기
        notifications.notifyFall("괜찮으세요?", "10초 안에 '괜찮아요'를 누르거나 손목을 두 번 돌리지 않으면 로봇카가 확인하러 갑니다", withCancel = true)
        bringToFront()
        watchScreenOn(true)
        main.postDelayed({ if (DemoState.fall?.phase == FallUi.Phase.ASKING) wakeScreen() }, WAKE_DELAY_MS)
        main.post(fallTick)
    }

    /** "괜찮아요": 카운트다운 중이면 취소, 확인 중·결과 화면이면 닫기 (로봇카 확인은 계속된다) */
    fun cancel() {
        watchScreenOn(false)
        if (fallTimer.cancel()) {
            main.removeCallbacks(fallTick)
            DemoState.fall = FallUi(FallUi.Phase.CANCELLED, 0, "괜찮다고 하셔서 알리지 않았어요")
            DemoState.log("🙆 괜찮아요 (취소)")
            Haptics.stop(context)
        } else {
            DemoState.fall = null // 결과 화면 닫기
        }
        notifications.cancelFall()
        main.postDelayed({ if (DemoState.fall?.phase == FallUi.Phase.CANCELLED) DemoState.fall = null }, CANCELLED_CLOSE_MS)
    }

    /**
     * "괜찮으세요?"를 묻는 동안 손목을 빠르게 두 번 돌렸다 (#141). [cancel]처럼 묻기를 끝내고 보호자에게 알리지 않는다.
     * 다만 쓰러진 사람의 버둥거림이 우연히 잡혔을 수도 있으니, 로봇카가 **조용히 한 번 보러 오게** 한다("쿵!"과 같은 길).
     * 쓰러져 있으면 카메라가 확인해 그때 알린다.
     */
    fun dismissByTwist() {
        if (DemoState.fall?.phase != FallUi.Phase.ASKING) return
        cancel()
        Haptics.pulse(context, longArrayOf(0, 80))
        DemoState.log("🙆 손목 두 번 돌려 괜찮아요")
        checkIn(fallImpactG, "🐶 그래도 로봇카가 한 번 보러 와요")
    }

    // ── 보러 오기·갤럭시 낙상 감지 ──

    /**
     * "보러 오기" 감지([JoltDetector], #141) → 로봇카가 묻지 않고 조용히 와서 **카메라로 확인**한다.
     * 방금(5분 안) 다른 일로 이미 불렀으면(손목 돌려 괜찮아요, 갤럭시 낙상 감지) 다시 부르지 않는다.
     */
    fun lookIn(jolt: JoltDetector.Jolt) {
        if (checkInAt?.let { System.currentTimeMillis() - it < LOOK_SAME_EVENT_MS } == true) {
            DemoState.log("· 보러 오기: 방금 이미 불렀어요")
            return
        }
        val why = when (jolt.reason) {
            JoltDetector.Reason.STILL -> "쿵! 뒤 15초 가만히"
            JoltDetector.Reason.DROP -> "쿵! 뒤 손목이 크게 내려감"
            JoltDetector.Reason.MODEL -> "학습 모델이 넘어진 것 같대요"
        }
        checkIn(jolt.impactG, "🐶 $why (${"%.1f".format(jolt.impactG)}g) → 로봇카가 보러 와요")
    }

    /**
     * 갤럭시 워치가 넘어짐을 감지했다 → 사용자가 답하기 전에 로봇카가 **바로 보러 온다** ("쿵!"과 같은 길).
     * 방금 "쿵!"으로 이미 부른 경우(같은 넘어짐)나 낙상 처리 중이면 다시 부르지 않는다.
     * 30초 동안 삼성 화면에 답이 없으면 [sendSamsungFall]이 따로 진짜 낙상 의심을 보낸다.
     */
    fun samsungCheckIn() {
        if (DemoState.fall != null) return
        if (checkInAt?.let { System.currentTimeMillis() - it < SAMSUNG_SAME_FALL_MS } == true) {
            DemoState.log("· 갤럭시 낙상 감지: 로봇카가 이미 보러 오는 중")
            return
        }
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(context, WatchLink.MSG_FALL, CarProtocol.fallSuspected(now, 0f, CarProtocol.SOURCE_CHECK))
        DemoState.log("🐶 갤럭시가 넘어짐을 감지했어요 → 로봇카가 보러 와요")
    }

    /**
     * 갤럭시 워치 기본 낙상 감지가 넘어짐을 알렸고, 삼성 화면에서 30초간 응답이 없었다 (#45, [SamsungFallListener]).
     * "괜찮아요"는 삼성 화면이 이미 물었으므로 우리 10초 카운트다운 없이 바로 로봇카 확인을 요청한다.
     * 우리 감지가 이미 같은 넘어짐을 처리 중이면 겹치지 않게 무시한다.
     */
    fun sendSamsungFall() {
        val phase = DemoState.fall?.phase
        // CONFIRMED: 바로 보러 온 로봇카가 이미 쓰러짐을 확인해 보호자에게 알렸다 → 또 보내지 않는다
        if (phase == FallUi.Phase.ASKING || phase == FallUi.Phase.SENT || phase == FallUi.Phase.CONFIRMED) {
            DemoState.log("· 삼성 낙상 감지: 이미 처리 중이라 건너뜀")
            return
        }
        PhoneLink.sendToPhone(
            context,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(System.currentTimeMillis(), 0f, SamsungFallWatcher.SOURCE),
        )
        DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "갤럭시 낙상 감지 → 로봇카가 확인하러 가는 중…")
        DemoState.log("🆘 갤럭시 워치 낙상 감지 → 폰 → 로봇카에 확인 요청")
        notifications.notifyFall("로봇카가 확인하러 가는 중", "갤럭시 워치 낙상 감지에 응답이 없어 카메라로 확인합니다", withCancel = false)
        closeLater(FallUi.Phase.SENT, SENT_TIMEOUT_MS)
    }

    // ── 로봇카 확인 결과 ──

    /** 로봇카의 낙상 확인 결과 (폰이 전달) */
    fun showResult(json: String) {
        val r = CarProtocol.parseFallResult(json) ?: return
        // "쿵!" 보러 온 결과가 괜찮음이면 팝업 없이 기록만 (#45)
        val wasCheckIn = checkInAt?.let { System.currentTimeMillis() - it < CHECK_IN_WAIT_MS } == true
        checkInAt = null
        if (wasCheckIn && !r.confirmed && DemoState.fall == null) {
            DemoState.log(r.message.ifEmpty { "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요" })
            return
        }
        DemoState.fall = FallUi(
            if (r.confirmed) FallUi.Phase.CONFIRMED else FallUi.Phase.NOT_CONFIRMED,
            0,
            r.message.ifEmpty { if (r.confirmed) "보호자에게 알렸어요" else "쓰러진 모습이 보이지 않았어요" },
        )
        DemoState.log(if (r.confirmed) "📨 낙상 확인 → 보호자 알림" else "👀 낙상 아님")
        if (r.confirmed) wakeScreen() // 보호자에게 알렸다는 것은 꼭 보이게
        notifications.notifyFall(if (r.confirmed) "보호자에게 알렸어요" else "낙상이 아니었어요", r.message, withCancel = false)
        // "낙상 아님"은 잠깐 보여 주고 닫는다. "알렸어요"는 사용자가 닫을 때까지 둔다
        if (!r.confirmed) closeLater(FallUi.Phase.NOT_CONFIRMED, RESULT_CLOSE_MS)
    }

    // ── 끝낼 때 ──

    /**
     * 서비스가 끝날 때(감지를 끔). 예약한 일(카운트다운 틱, 화면 닫기)을 지운다.
     * 카운트다운 중이었으면 **화면과 알림도 정리한다** (#138). 전에는 "괜찮으세요?" 화면이 멈춘 채 남아서
     * 앱을 열어 지워야 했다. 감지를 끈 것이므로 낙상 의심은 보내지 않는다.
     */
    fun release() {
        main.removeCallbacksAndMessages(null)
        watchScreenOn(false)
        if (fallTimer.cancel() || DemoState.fall?.phase == FallUi.Phase.ASKING) {
            DemoState.fall = null
            notifications.cancelFall()
            Haptics.stop(context)
            DemoState.log("· 감지가 꺼져서 낙상 확인을 멈췄어요")
        }
    }

    // ── 내부 도움 함수 ──

    /**
     * 로봇카가 무슨 일 있나 보러 와서 **카메라로 확인**한다 (#45).
     * 낙상 확인과 같은 길(source "check")로 보낸다. 로봇카가 다른 일을 하고 있으면 폰이 2분까지 기다렸다가 보낸다.
     * - 쓰러져 있으면: 낙상과 똑같이 보호자 앱 알림(사진)·문자
     * - 괜찮으면: 알림 없이 "무슨 소리가 들려서 와봤는데, 괜찮았어요" 기록만
     */
    private fun checkIn(impactG: Float, logLine: String) {
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(
            context,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(now, impactG, CarProtocol.SOURCE_CHECK),
        )
        DemoState.log(logLine)
    }

    private val fallTick = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            when (fallTimer.tick(now)) {
                FallAlertTimer.Phase.COUNTDOWN -> {
                    DemoState.fall = FallUi(FallUi.Phase.ASKING, fallTimer.secondsLeft(now), "괜찮으세요?")
                    if (fallTimer.secondsLeft(now) % 3 == 0) Haptics.pulse(context, longArrayOf(0, 200))
                    main.postDelayed(this, TICK_MS)
                }
                FallAlertTimer.Phase.SEND -> {
                    watchScreenOn(false)
                    PhoneLink.sendToPhone(
                        context,
                        WatchLink.MSG_FALL,
                        CarProtocol.fallSuspected(now, fallImpactG, fallSource),
                    )
                    DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "로봇카가 확인하러 가는 중…")
                    DemoState.log("🚗 폰 → 로봇카에 낙상 확인 요청")
                    notifications.notifyFall("로봇카가 확인하러 가는 중", "카메라로 상태를 확인합니다", withCancel = false)
                    closeLater(FallUi.Phase.SENT, SENT_TIMEOUT_MS)
                }
                else -> Unit
            }
        }
    }

    /**
     * [delayMs] 뒤에도 화면이 아직 [phase]면 닫는다. 로봇카 답이 안 와도(연결 끊김 등) 화면이 영영 남지 않게.
     * 그사이 다음 단계로 넘어갔으면(결과가 왔으면) 아무것도 안 한다.
     */
    private fun closeLater(phase: FallUi.Phase, delayMs: Long) {
        main.postDelayed({
            if (DemoState.fall?.phase != phase) return@postDelayed
            DemoState.fall = null
            notifications.cancelFall()
            if (phase == FallUi.Phase.SENT) DemoState.log("· 로봇카 확인 결과가 오지 않아 화면을 닫았어요 (폰·로봇카 연결을 확인해 주세요)")
        }, delayMs)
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
            if (DemoState.fall?.phase == FallUi.Phase.ASKING) bringToFront()
        }
    }
    private var watchingScreen = false

    private fun watchScreenOn(on: Boolean) {
        if (on == watchingScreen) return
        watchingScreen = on
        if (on) {
            context.registerReceiver(screenOn, IntentFilter(Intent.ACTION_SCREEN_ON))
        } else {
            runCatching { context.unregisterReceiver(screenOn) }
        }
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
        /** 보러 오기를 보낸 뒤 이 시간 안에 온 결과는 보러 온 결과로 본다 */
        private const val CHECK_IN_WAIT_MS = 5 * 60 * 1000L

        /** 카운트다운 화면을 고치는 간격 */
        private const val TICK_MS = 250L

        /** "괜찮다고 하셔서 알리지 않았어요"를 보여 주는 시간 */
        private const val CANCELLED_CLOSE_MS = 3000L

        /** 낙상 의심·확정 때 화면을 켜 두는 시간. 10초 카운트다운 + 여유 */
        private const val SCREEN_ON_MS = 15_000L

        /** 알림을 올린 뒤 화면을 켜기까지 기다리는 시간. 전체 화면 팝업이 먼저 앱을 열 틈 */
        private const val WAKE_DELAY_MS = 1_000L


        /** "로봇카가 확인하러 가는 중" 화면을 결과 없이 두는 최대 시간 */
        private const val SENT_TIMEOUT_MS = 3 * 60 * 1000L

        /** "낙상이 아니었어요" 화면을 보여 주는 시간 */
        private const val RESULT_CLOSE_MS = 30_000L

        /** "쿵!" 보러 오기 뒤 이 시간 안에 갤럭시 낙상 감지가 오면 같은 넘어짐으로 본다 */
        private const val SAMSUNG_SAME_FALL_MS = 60_000L

        /** 보러 오기를 이미 부른 뒤 이 시간 안의 보러 오기는 같은 일로 본다 ([JoltDetector]의 쉬는 시간과 같음) */
        private const val LOOK_SAME_EVENT_MS = 300_000L

        /** "다른 앱 위에 표시"가 허용됐나. 허용돼야 꺼진·시계 화면에서 "괜찮으세요?"를 확실히 앞으로 가져온다 */
        fun canBringToFront(context: Context): Boolean = Settings.canDrawOverlays(context)
    }
}
