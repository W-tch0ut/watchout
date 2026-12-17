// 백그라운드 감지 서비스 (포그라운드 서비스, health 종류). 로봇카 연결과 상관없이 낙상 감지를 켜 둔다 (#215).
// 서비스 수명·wakelock·요청(Intent action) 나눠 주기와 "켜 둘지" 판단(sync)만 하고, 센서 계산은 DetectionPipeline,
// 낙상 흐름은 FallFlow, 알림은 ServiceNotifications에 맡긴다 (#42, #45, #138, #141).
// 요청을 받으면 무엇을 먼저 할지(포그라운드로 올리기 먼저)는 ServiceStartPlan이 정한다 (#242).
package com.watchout.wear.core

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.ServiceStartPlan
import com.watchout.gesture.WatchLink

/**
 * 워치의 백그라운드 감지 서비스. 앱 화면을 닫아도 계속 돈다 (포그라운드 서비스 + 알림).
 *
 * **언제 켜 두나** ([shouldRun], #215): 보호자 폰에 찬 워치가 아니고, 낙상 감지가 켜져 있거나 로봇카에 연결돼 있을 때.
 * 전에는 폰 ↔ 로봇카 연결이 끊기면 감지도 꺼져서, 로봇카가 꺼져 있는 동안 넘어지면 아무도 몰랐다.
 * 지금은 로봇카가 없어도 낙상 의심을 폰에 보내고, 폰이 "로봇카에 연결되지 않아 확인하러 못 가요"를 돌려준다.
 * 켜고 끄기는 [sync] 한 곳에서 한다 (앱 열기, 폰 상태·모드가 바뀜, 낙상 감지 설정을 바꿈).
 *
 * 워치는 로봇카와 직접 말하지 않는다. 모든 것을 폰에 보내고, 폰이 로봇카에 전달한다.
 *
 * 여기서는 서비스 수명, CPU 깨워 두기(wakelock), 요청(Intent action) 나눠 주기만 한다.
 * - 센서·낙상·제스처 계산: [DetectionPipeline] (전용 스레드)
 * - 낙상 카운트다운·"쿵!" 보러 오기·결과 보여주기: [FallFlow]
 * - 알림: [ServiceNotifications]
 *
 * 화면과는 [WatchState]로 상태를 나눈다.
 */
class WatchOutService : Service(), DetectionPipeline.Listener {

    private lateinit var notifications: ServiceNotifications
    private lateinit var settings: DetectionSettings
    private lateinit var pipeline: DetectionPipeline
    private lateinit var fallFlow: FallFlow
    private val main = Handler(Looper.getMainLooper())
    private var wakeLock: PowerManager.WakeLock? = null

    // ── 서비스 수명 ──

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        // 여기서는 가벼운 일만 한다. 센서·낙상 모델 준비는 startForeground 뒤([startDetection])에 한다 (#242):
        // onCreate가 길면 그만큼 startForeground가 늦어져 "시간 안에 포그라운드로 안 올라옴"으로 앱이 죽는다
        notifications = ServiceNotifications(this)
        notifications.createChannels()
    }

    /**
     * 요청을 받는다. 무엇을 먼저 할지는 [ServiceStartPlan]이 정한다 (#242):
     * `startForegroundService()`로 온 시작 요청은 켜 둘 때가 아니어도 **먼저 [enterForeground]** 한 뒤 끈다.
     * 끌 때는 늘 `stopSelf(startId)`로 끈다. 그러면 뒤에 온 시작 요청이 남아 있을 때 서비스가 끝나지 않아서,
     * 그 요청이 startForeground 전에 끝나 앱이 죽는 일(2026-12-09 23:19)이 없다.
     */
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val request = when (intent?.action) {
            null -> ServiceStartPlan.Request.RESTART // 시스템이 죽은 서비스를 다시 켰다 (START_STICKY)
            ACTION_START -> ServiceStartPlan.Request.START
            else -> ServiceStartPlan.Request.WORK
        }
        when (ServiceStartPlan.decide(request, shouldRun(this), ready = ::pipeline.isInitialized)) {
            ServiceStartPlan.Step.FOREGROUND_AND_RUN -> if (enterForeground(startId)) startDetection()
            ServiceStartPlan.Step.FOREGROUND_THEN_STOP -> if (enterForeground(startId)) stopSelf(startId)
            ServiceStartPlan.Step.STOP -> stopSelf(startId)
            ServiceStartPlan.Step.DO_WORK -> intent?.let(::doWork)
        }
        // 메모리가 모자라 죽으면 시스템이 다시 켜 준다 (#215). 전에는 NOT_STICKY라 한 번 죽으면 앱을 열 때까지 감지가 꺼져 있었다
        return START_STICKY
    }

    /** 돌고 있는 서비스에 보낸 일 */
    private fun doWork(intent: Intent) {
        when (intent.action) {
            ACTION_SEND -> CarCommand.fromId(intent.getStringExtra(EXTRA_CMD) ?: "")?.let {
                PhoneCommands.send(this, it, CarButtons.SOURCE, null)
            }
            // 🐶 물어와: grab remote + 빛 신호(로봇카 연결돼 있을 때) → 차가 빛으로 주인을 찾고 인형을 가져온다.
            // 빛 판단에는 실제 명령 이름 grab을 넘긴다 (#325): 주인 앞이면 켜지 않고(#297), 폰이 막으면 되돌린다(#300)
            ACTION_FETCH_GAME -> PhoneCommands.send(
                this,
                json = CarProtocol.fetchGame(CarButtons.SOURCE, System.currentTimeMillis()),
                wireCmd = CarCommand.GRAB_REMOTE.wireCmd,
                logLine = "▶ ${CarButtons.FETCH_GAME.title}",
            )
            ACTION_TEST_FALL -> fallFlow.trigger(3.0f, CarProtocol.SOURCE_TEST_BUTTON)
            ACTION_CANCEL_FALL -> fallFlow.cancel()
            ACTION_FALL_RESULT -> intent.getStringExtra(EXTRA_JSON)?.let(fallFlow::showResult)
            ACTION_SAMSUNG_FALL -> fallFlow.sendSamsungFall()
            ACTION_SAMSUNG_CHECK -> fallFlow.samsungCheckIn()
        }
    }

    override fun onDestroy() {
        // 센서와 센서 스레드를 먼저 멈추고, 그다음 메인에 남은 일을 지운다. 감지를 시작하기 전에 끝났으면 만든 것이 없다
        if (::pipeline.isInitialized) pipeline.stop()
        if (::fallFlow.isInitialized) fallFlow.release()
        if (::settings.isInitialized) settings.unregister()
        main.removeCallbacksAndMessages(null)
        wakeLock?.let { if (it.isHeld) it.release() }
        val wasRunning = running
        running = false
        WatchState.detecting = false
        if (wasRunning) WatchState.log("⏹ 감지 멈춤")
        super.onDestroy()
    }

    /**
     * 포그라운드로 올린다. 막히면 "눌러서 켜기" 알림을 남기고 이 요청 번호로 끈다(false).
     * 시스템이 다시 켰을 때(START_STICKY) 앱이 백그라운드면 안드로이드 12+가 막을 수 있다. 앱을 열면 sync가 다시 켠다.
     */
    private fun enterForeground(startId: Int): Boolean {
        val notification = notifications.ongoing("낙상·제스처 감지 중")
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(Notifications.ID_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
            } else {
                startForeground(Notifications.ID_ONGOING, notification)
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "포그라운드 시작이 막힘: ${e.message}")
            notifyPending(this)
            stopSelf(startId)
            return false
        }
        return true
    }

    /** 감지를 시작한다 (포그라운드로 올린 뒤). 처음이면 센서·낙상 흐름을 만든다 */
    private fun startDetection() {
        PhoneLink.cancelNotification(this, Notifications.ID_PENDING)
        if (!::pipeline.isInitialized) {
            fallFlow = FallFlow(this, notifications)
            // 낙상 감지만 끄면(서비스는 제스처 때문에 계속) 묻던 "괜찮으세요?"를 정리하고 보내지 않고,
            // CPU 깨워 두기도 놓는다. 다시 켜면 다시 쥔다 (#259)
            settings = DetectionSettings(this, onFallChanged = { on ->
                if (!on) fallFlow.detectionOff()
                if (running) updateCpuHold()
            }).also { it.register() }
            pipeline = DetectionPipeline(this, settings, fallFlow, this)
        }
        if (pipeline.running) return
        pipeline.start()
        running = true
        updateCpuHold()
        WatchState.detecting = true
        WatchState.log("👂 낙상·제스처 감지 시작")
        // 앱 프로세스가 새로 떴으면 로봇카 연결 상태를 모른다. 폰이 마지막으로 알려 준 것을 읽는다 (빛 신호, #242)
        PhoneLink.loadStatus(this)
    }

    /**
     * 낙상 감지가 켜져 있으면 CPU를 깨워 두고, 꺼져 있으면(로봇카 연결 때문에 제스처만 보는 중) 놓는다 (#259).
     * 제스처는 손목을 들어 화면을 볼 때 쓰는 것이라 화면이 꺼진 동안 CPU를 붙잡을 만큼 급하지 않다.
     * 낙상 감지는 전과 똑같이 감지하는 동안 계속 쥔다.
     */
    private fun updateCpuHold() {
        if (settings.fallOn) {
            holdCpu()
        } else {
            main.removeCallbacks(renewCpu)
            wakeLock?.let { if (it.isHeld) it.release() }
        }
    }

    /**
     * 화면이 꺼져도 센서가 멈추지 않게 CPU를 깨워 둔다 (배터리를 많이 쓴다). **낙상 감지하는 동안 계속** 잡는다 (#215).
     * 전에는 4시간 뒤 저절로 풀려서 그 뒤로는 화면이 꺼지면 낙상 감지가 멈출 수 있었다.
     * 시간 없이 쥐면 실수로 안 놓았을 때 배터리가 다 닳으니, [WAKE_LOCK_MS]만큼씩 쥐고 [WAKE_RENEW_MS]마다 이어 붙인다.
     * 서비스가 끝나면([onDestroy]) 놓고 이어 붙이기도 멈춘다.
     */
    private fun holdCpu() {
        val lock = wakeLock ?: getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "watchout:service")
            .apply { setReferenceCounted(false) } // 여러 번 쥐어도 한 번 놓으면 풀리게
            .also { wakeLock = it }
        lock.acquire(WAKE_LOCK_MS)
        main.removeCallbacks(renewCpu)
        main.postDelayed(renewCpu, WAKE_RENEW_MS)
    }

    private val renewCpu = Runnable { if (running) updateCpuHold() }

    // ── 감지 결과 (메인 스레드) ──

    override fun onFallSuspected(impactG: Float) = fallFlow.trigger(impactG, CarProtocol.SOURCE_SENSOR)

    override fun onJolt(jolt: JoltDetector.Jolt) = fallFlow.lookIn(jolt)

    override fun onTwistDismiss() = fallFlow.dismissByTwist()

    override fun onGesture(gesture: CustomGesture) {
        Haptics.pulse(this, longArrayOf(0, 60, 80, 60))
        PhoneCommands.send(this, gesture.command, CarProtocol.SOURCE_GESTURE, gesture.name)
    }

    companion object {
        // ── 설정 (SharedPreferences, DetectionSettings·WatchViewModel이 같이 쓴다) ──

        const val PREFS = "demo"
        const val KEY_FALL_ON = "fall_on"
        const val KEY_DEV_MODE = "dev_mode"

        /** 화면이 켜져 있을 때만 제스처를 받는다 (손목을 들어 화면을 볼 때만, 기본 켜짐) */
        const val KEY_GESTURE_SCREEN_ONLY = "gesture_screen_only"
        const val KEY_FALL_MODEL_ON = "fall_model_on"
        private const val TAG = "WatchOutService"

        /** CPU 깨워 두기를 한 번에 쥐는 시간. 감지하는 동안 [WAKE_RENEW_MS]마다 다시 쥔다 */
        private const val WAKE_LOCK_MS = 60 * 60 * 1000L
        private const val WAKE_RENEW_MS = 30 * 60 * 1000L

        // ── 요청 (Intent action) ──

        private const val ACTION_START = "watchout.START"
        private const val ACTION_SEND = "watchout.SEND"
        private const val ACTION_TEST_FALL = "watchout.TEST_FALL"
        private const val ACTION_FETCH_GAME = "watchout.FETCH_GAME"
        private const val ACTION_CANCEL_FALL = "watchout.CANCEL_FALL"
        private const val ACTION_FALL_RESULT = "watchout.FALL_RESULT"
        private const val ACTION_SAMSUNG_FALL = "watchout.SAMSUNG_FALL"
        private const val ACTION_SAMSUNG_CHECK = "watchout.SAMSUNG_CHECK"
        private const val EXTRA_CMD = "cmd"
        private const val EXTRA_JSON = "json"

        /** 감지 서비스가 돌고 있나 (이 앱 프로세스 안). 요청을 서비스에 넘길지 정할 때 본다 */
        @Volatile
        var running = false
            private set

        // ── 켜고 끄기 (메인 스레드) ──

        /**
         * 감지 서비스를 켜 둘 때인가 (#215): 보호자 폰에 찬 워치가 아니고(#113),
         * 낙상 감지가 켜져 있거나(설정, 기본 켜짐) 로봇카에 연결돼 있을 때(제스처). 로봇카가 끊겨도 낙상 감지는 계속한다.
         */
        fun shouldRun(context: Context): Boolean {
            if (PhoneLink.isGuardian(context)) return false
            val fallOn = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY_FALL_ON, true)
            return fallOn || WatchState.connection == WatchState.Connection.CONNECTED
        }

        /** [shouldRun]에 맞춰 켜거나 끈다. 앱 열기·폰 상태·모드·설정이 바뀔 때 부른다 */
        fun sync(context: Context) {
            if (!shouldRun(context)) {
                if (running) stop(context)
                return
            }
            if (running) return // 이미 돌고 있으면 다시 시작하지 않는다 (백그라운드에서 다시 시작하면 막힐 수 있다)
            try {
                context.startForegroundService(Intent(context, WatchOutService::class.java).setAction(ACTION_START))
            } catch (e: IllegalStateException) {
                // 안드로이드 12+는 앱이 화면에 없을 때 포그라운드 서비스를 못 띄우게 막을 수 있다.
                // 그러면 "눌러서 켜기" 알림을 띄우고, 앱을 열면(PhoneLink.onAppOpened → sync) 켠다.
                Log.w(TAG, "백그라운드에서 감지 시작이 막힘: ${e.message}")
                notifyPending(context)
            }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, WatchOutService::class.java))
        }

        /** 로봇카 상태가 올 때마다 sync가 다시 부를 수 있어서, 떠 있는 동안은 다시 울리지 않는다 (#259) */
        private fun notifyPending(context: Context) =
            PhoneLink.notify(context, Notifications.ID_PENDING, "낙상 감지가 꺼져 있어요", "눌러서 낙상·제스처 감지를 켜 주세요", alertOnce = true)

        /** 낙상 알림의 "괜찮아요" 버튼이 보내는 Intent ([ServiceNotifications]) */
        internal fun cancelFallIntent(context: Context): Intent =
            Intent(context, WatchOutService::class.java).setAction(ACTION_CANCEL_FALL)

        // ── 다른 곳에서 부르는 입구 ──

        fun send(context: Context, cmd: CarCommand) = request(context, ACTION_SEND, EXTRA_CMD to cmd.id)
        fun fetchGame(context: Context) = request(context, ACTION_FETCH_GAME)
        fun testFall(context: Context) = request(context, ACTION_TEST_FALL)
        fun cancelFall(context: Context) = request(context, ACTION_CANCEL_FALL)
        fun fallResult(context: Context, json: String) = request(context, ACTION_FALL_RESULT, EXTRA_JSON to json)

        /** 갤럭시 낙상 감지 즉시: 로봇카가 보러 온다. 감지 서비스가 꺼져 있으면(낙상 감지를 끔) 하지 않는다 */
        fun samsungCheck(context: Context) = request(context, ACTION_SAMSUNG_CHECK)

        /**
         * 갤럭시 워치 낙상 감지 → 로봇카 확인 요청 (#45). 감지 서비스가 돌고 있으면 서비스가 보내고(화면·실패 알림),
         * 꺼져 있어도 폰에는 보낸다 (폰이 로봇카에 전달하거나 "로봇카 연결 안 됨"을 알린다).
         */
        fun samsungFall(context: Context) {
            if (running) {
                request(context, ACTION_SAMSUNG_FALL)
                return
            }
            val json = CarProtocol.fallSuspected(System.currentTimeMillis(), 0f, CarProtocol.SOURCE_SAMSUNG)
            PhoneLink.sendReliably(context, WatchLink.MSG_FALL, json) { ok ->
                WatchState.log(if (ok) "🆘 갤럭시 워치 낙상 감지 → 폰에 알림 (감지 서비스 꺼짐)" else "⚠ 갤럭시 워치 낙상 감지를 폰에 못 보냈어요")
                if (!ok) PhoneLink.notify(context, Notifications.ID_PENDING, "폰에 못 보냈어요", "갤럭시 낙상 감지를 폰에 알리지 못했어요. 폰 연결을 확인해 주세요")
            }
        }

        /** 서비스에 요청을 보낸다. 감지 서비스가 꺼져 있으면 보내지 않는다 (서비스가 없는데 낙상 흐름을 시작하지 않게) */
        private fun request(context: Context, action: String, extra: Pair<String, String>? = null) {
            if (!running) return
            runCatching {
                context.startService(
                    Intent(context, WatchOutService::class.java).setAction(action).apply {
                        extra?.let { putExtra(it.first, it.second) }
                    },
                )
            }.onFailure { Log.w(TAG, "서비스에 요청을 못 보냄 ($action): ${it.message}") }
        }
    }
}
