// 백그라운드 감지 서비스 (포그라운드 서비스, health 종류). 폰이 로봇카에 연결되면 켜진다.
// 서비스 수명·wakelock·요청(Intent action) 나눠 주기만 하고, 센서 계산은 DetectionPipeline,
// 낙상 흐름은 FallFlow, 알림은 ServiceNotifications에 맡긴다 (#42, #45, #138, #141).
package com.watchout.wear.demo

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.WatchLink

/**
 * 데모의 백그라운드 서비스. 앱 화면을 닫아도 계속 돈다 (포그라운드 서비스 + 알림).
 *
 * 폰이 로봇카에 연결하면([PhoneLink]가 상태를 받고) 시작하고, 폰이 연결을 끊으면 멈춘다.
 * 워치는 로봇카와 직접 말하지 않는다. 모든 것을 폰에 보내고, 폰이 로봇카에 전달한다.
 *
 * 여기서는 서비스 수명, 화면 켜짐 유지(wakelock), 요청(Intent action) 나눠 주기만 한다.
 * - 센서·낙상·제스처 계산: [DetectionPipeline] (전용 스레드)
 * - 낙상 카운트다운·"쿵!" 보러 오기·결과 보여주기: [FallFlow]
 * - 알림: [ServiceNotifications]
 *
 * 화면과는 [DemoState]로 상태를 나눈다.
 */
class WatchOutService : Service(), DetectionPipeline.Listener {

    private lateinit var notifications: ServiceNotifications
    private lateinit var settings: DetectionSettings
    private lateinit var pipeline: DetectionPipeline
    private lateinit var fallFlow: FallFlow
    private var wakeLock: PowerManager.WakeLock? = null

    // ── 서비스 수명 ──

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        notifications = ServiceNotifications(this)
        notifications.createChannels()
        settings = DetectionSettings(this).also { it.register() }
        pipeline = DetectionPipeline(this, settings, this)
        fallFlow = FallFlow(this, notifications)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> start()
            ACTION_SEND -> CarCommand.fromId(intent.getStringExtra(EXTRA_CMD) ?: "")?.let { PhoneCommands.send(this, it, CarButtons.SOURCE, null) }
            ACTION_TEST_FALL -> fallFlow.trigger(3.0f, "test_button")
            ACTION_CANCEL_FALL -> fallFlow.cancel()
            ACTION_FALL_RESULT -> intent.getStringExtra(EXTRA_JSON)?.let(fallFlow::showResult)
            ACTION_SAMSUNG_FALL -> fallFlow.sendSamsungFall()
            ACTION_SAMSUNG_CHECK -> fallFlow.samsungCheckIn()
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        // 센서와 센서 스레드를 먼저 멈추고, 그다음 메인에 남은 일을 지운다
        pipeline.stop()
        fallFlow.release()
        settings.unregister()
        wakeLock?.let { if (it.isHeld) it.release() }
        DemoState.log("⏹ 감지 멈춤")
        super.onDestroy()
    }

    private fun start() {
        val notification = notifications.ongoing("${DemoState.carName ?: "로봇카"} 연결됨 · 제스처 듣는 중")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(Notifications.ID_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
        } else {
            startForeground(Notifications.ID_ONGOING, notification)
        }
        if (pipeline.running) return
        // 화면이 꺼져도 센서가 멈추지 않게 CPU를 깨워 둔다 (데모용. 배터리를 많이 쓴다)
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "watchout:service")
            .apply { acquire(WAKE_LOCK_MS) }
        pipeline.start()
        DemoState.log("👂 제스처·낙상 감지 시작")
    }

    // ── 감지 결과 (메인 스레드) ──

    override fun onFallSuspected(impactG: Float) = fallFlow.trigger(impactG, "sensor")

    override fun onJolt(jolt: JoltDetector.Jolt) = fallFlow.lookIn(jolt)

    override fun onTwistDismiss() = fallFlow.dismissByTwist()

    override fun onGesture(gesture: CustomGesture) {
        Haptics.pulse(this, longArrayOf(0, 60, 80, 60))
        PhoneCommands.send(this, gesture.command, "gesture", gesture.name)
    }

    companion object {
        // ── 설정 (SharedPreferences, DetectionSettings·DemoViewModel이 같이 쓴다) ──

        const val PREFS = "demo"
        const val KEY_FALL_ON = "fall_on"
        const val KEY_DEV_MODE = "dev_mode"

        /** 화면이 켜져 있을 때만 제스처를 받는다 (손목을 들어 화면을 볼 때만, 기본 켜짐) */
        const val KEY_GESTURE_SCREEN_ONLY = "gesture_screen_only"
        const val KEY_FALL_MODEL_ON = "fall_model_on"
        private const val TAG = "WatchOutService"

        /** 화면이 꺼져도 센서가 멈추지 않게 CPU를 깨워 두는 최대 시간 (4시간) */
        private const val WAKE_LOCK_MS = 4 * 60 * 60 * 1000L

        // ── 요청 (Intent action) ──

        private const val ACTION_START = "watchout.START"
        private const val ACTION_SEND = "watchout.SEND"
        private const val ACTION_TEST_FALL = "watchout.TEST_FALL"
        private const val ACTION_CANCEL_FALL = "watchout.CANCEL_FALL"
        private const val ACTION_FALL_RESULT = "watchout.FALL_RESULT"
        private const val ACTION_SAMSUNG_FALL = "watchout.SAMSUNG_FALL"
        private const val ACTION_SAMSUNG_CHECK = "watchout.SAMSUNG_CHECK"
        private const val EXTRA_CMD = "cmd"
        private const val EXTRA_JSON = "json"

        // ── 다른 곳에서 부르는 입구 ──

        /** 감지 시작 (폰이 로봇카에 연결했을 때). 앱이 백그라운드면 안드로이드가 막을 수 있다 → 예외 */
        fun start(context: Context) {
            context.startForegroundService(Intent(context, WatchOutService::class.java).setAction(ACTION_START))
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, WatchOutService::class.java))
        }

        /** 낙상 알림의 "괜찮아요" 버튼이 보내는 Intent ([ServiceNotifications]) */
        internal fun cancelFallIntent(context: Context): Intent =
            Intent(context, WatchOutService::class.java).setAction(ACTION_CANCEL_FALL)

        fun send(context: Context, cmd: CarCommand) = request(context, ACTION_SEND, EXTRA_CMD to cmd.id)
        fun testFall(context: Context) = request(context, ACTION_TEST_FALL)
        fun cancelFall(context: Context) = request(context, ACTION_CANCEL_FALL)
        fun fallResult(context: Context, json: String) = request(context, ACTION_FALL_RESULT, EXTRA_JSON to json)

        /** 갤럭시 낙상 감지 즉시: 로봇카가 보러 온다. 서비스가 꺼져 있으면(로봇카 연결 안 됨) 할 일이 없다 */
        fun samsungCheck(context: Context) {
            if (DemoState.connection != DemoState.Connection.OFF) request(context, ACTION_SAMSUNG_CHECK)
        }

        /**
         * 갤럭시 워치 낙상 감지 → 로봇카 확인 요청 (#45). 감지 서비스가 돌고 있으면 서비스가 보내고,
         * 로봇카에 연결돼 있지 않으면 그래도 폰에 보낸다 (폰이 "로봇카 연결 안 됨"을 기록하고 알린다).
         */
        fun samsungFall(context: Context) {
            if (DemoState.connection != DemoState.Connection.OFF) {
                request(context, ACTION_SAMSUNG_FALL)
                return
            }
            PhoneLink.sendToPhone(
                context,
                WatchLink.MSG_FALL,
                CarProtocol.fallSuspected(System.currentTimeMillis(), 0f, SamsungFallWatcher.SOURCE),
            )
            onMain { DemoState.log("🆘 갤럭시 워치 낙상 감지 → 폰에 알림 (로봇카 연결 안 됨)") }
        }

        /** 서비스에 요청을 보낸다. 로봇카 연결이 꺼져 있으면(서비스가 없으면) 보내지 않는다 */
        private fun request(context: Context, action: String, extra: Pair<String, String>? = null) {
            if (DemoState.connection == DemoState.Connection.OFF) return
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
