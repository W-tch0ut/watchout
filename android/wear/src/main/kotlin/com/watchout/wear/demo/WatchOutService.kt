package com.watchout.wear.demo

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.FallAlertTimer
import com.watchout.gesture.FallDetector
import com.watchout.gesture.HeightTracker
import com.watchout.gesture.ImpactProbe
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.MotionSegmenter
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.SensorSample
import com.watchout.gesture.WatchLink
import com.watchout.gesture.WearingHand
import com.watchout.wear.MainActivity
import com.watchout.wear.SensorStreamer

/**
 * 데모의 백그라운드 서비스. 앱 화면을 닫아도 계속 돈다 (포그라운드 서비스 + 알림).
 *
 * 폰이 로봇카에 연결하면([PhoneLink]가 상태를 받고) 시작하고, 폰이 연결을 끊으면 멈춘다.
 * 워치는 로봇카와 직접 말하지 않는다. 모든 것을 폰에 보내고, 폰이 로봇카에 전달한다.
 *
 * 센서를 계속 읽어서
 * - 동작이 하나 끝날 때마다 "내 제스처"와 비교하고([DtwMatcher]), 맞으면 명령을 폰에 보낸다.
 * - 낙상을 감시하다가([FallDetector]) 의심되면 "괜찮으세요?" 10초 카운트다운([FallAlertTimer])을 한다.
 *   10초 안에 취소가 없으면 폰에 낙상 의심을 보내고(→ 로봇카가 카메라로 확인), 결과를 기다린다.
 *
 * 화면과는 [DemoState]로 상태를 나누고, 요청은 Intent action으로 받는다.
 */
class WatchOutService : Service() {

    private val main = Handler(Looper.getMainLooper())

    // 센서 받기·낙상·제스처 계산은 전용 스레드에서 (#113). 화면을 바꾸는 일만 main으로 넘긴다
    private var sensorThread: android.os.HandlerThread? = null
    private var sensorHandler: Handler? = null
    private lateinit var streamer: SensorStreamer
    private var running = false
    private var wakeLock: PowerManager.WakeLock? = null

    private val segmenter = MotionSegmenter()
    // 기압계로 손목 높이를 보면, 손목에 자유낙하가 없는 실제 넘어짐도 잡을 수 있다 (#45)
    private val height = HeightTracker()
    private val fallDetector = FallDetector(height = height)
    private val joltDetector = JoltDetector(height = height)
    private val impactProbe = ImpactProbe()
    private val devMode get() = prefs().getBoolean(KEY_DEV_MODE, false)

    /** "쿵!" 보러 오기를 보낸 시각 (결과를 기다리는 중). 없으면 null */
    private var checkInAt: Long? = null
    private val fallTimer = FallAlertTimer()
    private var fallImpactG = 0f
    private var fallSource = ""

    private var gestures: List<CustomGesture> = emptyList()
    private var gesturesVersion = -1
    private var hand = WearingHand.LEFT
    private var lastHitMs = Long.MIN_VALUE / 2

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        streamer = SensorStreamer(this)
        createChannels()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> start()
            ACTION_STOP -> stopSelf()
            ACTION_SEND -> CarCommand.fromId(intent.getStringExtra(EXTRA_CMD) ?: "")?.let { sendCommand(it, "button", null) }
            ACTION_TEST_FALL -> triggerFall(3.0f, "test_button")
            ACTION_CANCEL_FALL -> cancelFall()
            ACTION_FALL_RESULT -> intent.getStringExtra(EXTRA_JSON)?.let(::showFallResult)
            ACTION_SAMSUNG_FALL -> sendSamsungFall()
            ACTION_SAMSUNG_CHECK -> samsungCheckIn()
        }
        return START_NOT_STICKY
    }

    private fun start() {
        val notification = ongoingNotification("${DemoState.carName ?: "로봇카"} 연결됨 · 제스처 듣는 중")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(NOTIFY_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
        } else {
            startForeground(NOTIFY_ONGOING, notification)
        }
        if (running) return
        running = true
        hand = runCatching {
            WearingHand.valueOf(getSharedPreferences("gesture_tool", MODE_PRIVATE).getString("hand", null) ?: "")
        }.getOrDefault(WearingHand.LEFT)
        // 화면이 꺼져도 센서가 멈추지 않게 CPU를 깨워 둔다 (데모용. 배터리를 많이 쓴다)
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "watchout:service")
            .apply { acquire(4 * 60 * 60 * 1000L) }
        height.reset()
        val thread = android.os.HandlerThread("watchout-sensors").apply { start() }
        sensorThread = thread
        val h = Handler(thread.looper)
        sensorHandler = h
        streamer.start(onPressure = { t, hPa -> height.onPressure(t, hPa) }, handler = h, onSample = ::onSample)
        DemoState.log("👂 제스처·낙상 감지 시작")
    }

    // ---------- 센서 ----------

    private fun onSample(s: SensorSample) {
        if (prefs().getBoolean(KEY_FALL_ON, true)) {
            fallDetector.onSample(s)?.let { g -> main.post { triggerFall(g, "sensor") } }
            // "쿵!" → 로봇카가 하던 일이 없으면 강아지처럼 보러 온다 (#45). 낙상 처리 중이면 그쪽이 맡는다
            // 넘어져서 가만히 있으면 2.5초 뒤 낙상("괜찮으세요?")이 시작되므로, 3초 기다렸다가 그때도 낙상이 아니면 보낸다
            // (같은 넘어짐으로 로봇카에 두 번 요청하지 않게)
            joltDetector.onSample(s)?.let { g ->
                main.postDelayed({ if (DemoState.fall == null) checkIn(g) }, CHECK_IN_DELAY_MS)
            }
        }
        // 큰 충격마다 요약(크기·가벼움·높이)을 logcat에 남긴다 (기준값 맞추기용, 원본 값은 남기지 않음)
        // 화면 로그(🚗 화면)에는 개발자 모드일 때만 보여준다
        run {
            impactProbe.onSample(s)?.let { sum ->
                // 2.5초 뒤 손목이 얼마나 내려가 있는지도 같이 남긴다 (기압계가 없으면 "높이 ?")
                val at = s.timestampMs
                // 높이는 센서 스레드에서 계산하고(기압 값과 같은 스레드), 화면 로그만 main으로
                sensorHandler?.postDelayed({
                    val drop = height.lastMs?.let { height.dropSince(at, it) }
                    val line = "$sum 높이↓=" + (drop?.let { "%.2fm".format(it) } ?: "?")
                    android.util.Log.i("WatchOutImpact", line)
                    if (devMode) main.post { DemoState.log("· 충격 $line") }
                }, PROBE_HEIGHT_DELAY_MS)
            }
        }
        if (DemoState.registering || DemoState.fall != null) return
        val frames = segmenter.onSample(s.normalizedFor(hand)) ?: return
        if (gesturesVersion != DemoState.gesturesVersion) {
            gestures = CustomGestureStore(this).load()
            gesturesVersion = DemoState.gesturesVersion
        }
        if (gestures.isEmpty()) return
        // 한 번 알아들으면 잠깐 쉰다. 손짓 하나가 여러 번 잡히거나, 손을 내리는 동작이 또 잡히지 않게
        if (s.timestampMs - lastHitMs < HIT_COOLDOWN_MS) return
        val shape = DtwMatcher.shape(frames)
        // 개발자 모드: 동작마다 가장 가까운 제스처와 거리/기준을 기록해서 기준을 맞출 수 있게 한다
        // 심박 광센서(PPG)가 동작 중 얼마나 변했는지도 같이 남긴다 (배율 맞추기용. "광 -"이면 PPG 값이 안 들어옴)
        if (prefs().getBoolean(KEY_DEV_MODE, false)) {
            val ppg = if (s.ppg.isNaN()) "광 -" else "광 %.1f".format(DtwMatcher.peakPpg(shape))
            DtwMatcher.explain(shape, gestures)?.let {
                android.util.Log.i("WatchOutGesture", "$it $ppg")
                main.post { DemoState.log("· $it $ppg") }
            }
        }
        val hit = DtwMatcher.match(shape, gestures) ?: return
        lastHitMs = s.timestampMs
        main.post {
            Haptics.pulse(this, longArrayOf(0, 60, 80, 60))
            sendCommand(hit.gesture.command, "gesture", hit.gesture.name)
        }
    }

    /**
     * "쿵!" 감지 → 로봇카가 강아지처럼 무슨 일 있나 보러 와서 **카메라로 확인**한다 (#45).
     * 낙상 확인과 같은 길(source "check")로 보낸다. 로봇카가 다른 일을 하고 있으면 폰이 보내지 않는다.
     * - 쓰러져 있으면: 낙상과 똑같이 보호자 앱 알림(사진)·문자
     * - 괜찮으면: 알림 없이 "무슨 소리가 들려서 와봤는데, 괜찮았어요" 기록만
     */
    private fun checkIn(impactG: Float) {
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(
            this,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(now, impactG, CarProtocol.SOURCE_CHECK),
        )
        DemoState.log("🐶 쿵! (${"%.1f".format(impactG)}g) 로봇카가 보러 와요")
    }

    /** 명령을 폰에 보낸다. 폰이 로봇카에 전달한다 */
    private fun sendCommand(cmd: CarCommand, source: String, gesture: String?) {
        PhoneLink.sendToPhone(this, WatchLink.MSG_CMD, CarProtocol.command(cmd, source, gesture, System.currentTimeMillis()))
        DemoState.log(if (gesture != null) "✋ $gesture → ${cmd.label}" else "▶ ${cmd.label}")
        // "이리 와"면 화면을 깜빡여 로봇카가 나를 찾게 하고, 다른 명령이면 깜빡임을 끈다 (#102)
        Beacon.onCommandSent(this, cmd.wireCmd)
    }

    // ---------- 낙상 ----------

    private fun triggerFall(impactG: Float, source: String) {
        if (DemoState.fall?.phase == FallUi.Phase.ASKING) return
        fallImpactG = impactG
        fallSource = source
        fallTimer.reset()
        fallTimer.start(System.currentTimeMillis())
        DemoState.fall = FallUi(FallUi.Phase.ASKING, 10, "괜찮으세요?")
        DemoState.log("⚠ 낙상 의심 (${"%.1f".format(impactG)}g)")
        Haptics.pulse(this, longArrayOf(0, 500, 300, 500, 300, 500))
        notifyFall("괜찮으세요?", "10초 안에 '괜찮아요'를 누르지 않으면 로봇카가 확인하러 갑니다", withCancel = true)
        main.post(fallTick)
    }

    private val fallTick = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            when (fallTimer.tick(now)) {
                FallAlertTimer.Phase.COUNTDOWN -> {
                    DemoState.fall = FallUi(FallUi.Phase.ASKING, fallTimer.secondsLeft(now), "괜찮으세요?")
                    if (fallTimer.secondsLeft(now) % 3 == 0) Haptics.pulse(this@WatchOutService, longArrayOf(0, 200))
                    main.postDelayed(this, 250)
                }
                FallAlertTimer.Phase.SEND -> {
                    PhoneLink.sendToPhone(
                        this@WatchOutService,
                        WatchLink.MSG_FALL,
                        CarProtocol.fallSuspected(now, fallImpactG, fallSource),
                    )
                    DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "로봇카가 확인하러 가는 중…")
                    DemoState.log("🚗 폰 → 로봇카에 낙상 확인 요청")
                    notifyFall("로봇카가 확인하러 가는 중", "카메라로 상태를 확인합니다", withCancel = false)
                }
                else -> Unit
            }
        }
    }

    /**
     * 갤럭시 워치 기본 낙상 감지가 넘어짐을 알렸고, 삼성 화면에서 30초간 응답이 없었다 (#45, [SamsungFallListener]).
     * "괜찮아요"는 삼성 화면이 이미 물었으므로 우리 10초 카운트다운 없이 바로 로봇카 확인을 요청한다.
     * 우리 감지가 이미 같은 넘어짐을 처리 중이면 겹치지 않게 무시한다.
     */
    /**
     * 갤럭시 워치가 넘어짐을 감지했다 → 사용자가 답하기 전에 로봇카가 **바로 보러 온다** ("쿵!"과 같은 길).
     * 방금 "쿵!"으로 이미 부른 경우(같은 넘어짐)나 낙상 처리 중이면 다시 부르지 않는다.
     * 30초 동안 삼성 화면에 답이 없으면 [sendSamsungFall]이 따로 진짜 낙상 의심을 보낸다.
     */
    private fun samsungCheckIn() {
        if (DemoState.fall != null) return
        if (checkInAt?.let { System.currentTimeMillis() - it < SAMSUNG_SAME_FALL_MS } == true) {
            DemoState.log("· 갤럭시 낙상 감지: 로봇카가 이미 보러 오는 중")
            return
        }
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(this, WatchLink.MSG_FALL, CarProtocol.fallSuspected(now, 0f, CarProtocol.SOURCE_CHECK))
        DemoState.log("🐶 갤럭시가 넘어짐을 감지했어요 → 로봇카가 보러 와요")
    }

    private fun sendSamsungFall() {
        val phase = DemoState.fall?.phase
        // CONFIRMED: 바로 보러 온 로봇카가 이미 쓰러짐을 확인해 보호자에게 알렸다 → 또 보내지 않는다
        if (phase == FallUi.Phase.ASKING || phase == FallUi.Phase.SENT || phase == FallUi.Phase.CONFIRMED) {
            DemoState.log("· 삼성 낙상 감지: 이미 처리 중이라 건너뜀")
            return
        }
        PhoneLink.sendToPhone(
            this,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(System.currentTimeMillis(), 0f, SamsungFallWatcher.SOURCE),
        )
        DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "갤럭시 낙상 감지 → 로봇카가 확인하러 가는 중…")
        DemoState.log("🆘 갤럭시 워치 낙상 감지 → 폰 → 로봇카에 확인 요청")
        notifyFall("로봇카가 확인하러 가는 중", "갤럭시 워치 낙상 감지에 응답이 없어 카메라로 확인합니다", withCancel = false)
    }

    private fun cancelFall() {
        if (fallTimer.cancel()) {
            main.removeCallbacks(fallTick)
            DemoState.fall = FallUi(FallUi.Phase.CANCELLED, 0, "괜찮다고 하셔서 알리지 않았어요")
            DemoState.log("🙆 괜찮아요 (취소)")
            Haptics.stop(this)
        } else {
            DemoState.fall = null // 결과 화면 닫기
        }
        getSystemService(NotificationManager::class.java).cancel(NOTIFY_FALL)
        main.postDelayed({ if (DemoState.fall?.phase == FallUi.Phase.CANCELLED) DemoState.fall = null }, 3000)
    }

    /** 로봇카의 낙상 확인 결과 (폰이 전달) */
    private fun showFallResult(json: String) {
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
        notifyFall(if (r.confirmed) "보호자에게 알렸어요" else "낙상이 아니었어요", r.message, withCancel = false)
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        if (running) streamer.stop()
        sensorThread?.quitSafely()
        sensorThread = null
        sensorHandler = null
        running = false
        wakeLock?.let { if (it.isHeld) it.release() }
        DemoState.log("⏹ 감지 멈춤")
        super.onDestroy()
    }

    // ---------- 알림 ----------

    private fun createChannels() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_ONGOING, "로봇카 연결", NotificationManager.IMPORTANCE_LOW))
        nm.createNotificationChannel(
            NotificationChannel(CH_FALL, "낙상 알림", NotificationManager.IMPORTANCE_HIGH).apply { enableVibration(true) },
        )
    }

    private fun openAppIntent(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun ongoingNotification(text: String): Notification =
        Notification.Builder(this, CH_ONGOING)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentTitle("WatchOut")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(openAppIntent())
            .build()

    private fun notifyFall(title: String, text: String, withCancel: Boolean) {
        val b = Notification.Builder(this, CH_FALL)
            .setSmallIcon(android.R.drawable.stat_sys_warning)
            .setContentTitle(title)
            .setContentText(text)
            .setCategory(Notification.CATEGORY_ALARM)
            .setContentIntent(openAppIntent())
            .setAutoCancel(true)
        if (withCancel) {
            // 앱 화면이 꺼져 있어도 "괜찮으세요?" 팝업(앱 화면)을 바로 띄운다.
            // 권한이 없는 기기에서는 일반 알림(헤드업)으로 대신 뜬다.
            b.setFullScreenIntent(openAppIntent(), true)
            val cancel = PendingIntent.getService(
                this, 1, Intent(this, WatchOutService::class.java).setAction(ACTION_CANCEL_FALL),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            b.addAction(Notification.Action.Builder(null, "괜찮아요", cancel).build())
        }
        getSystemService(NotificationManager::class.java).notify(NOTIFY_FALL, b.build())
    }

    private fun prefs() = getSharedPreferences(PREFS, MODE_PRIVATE)

    companion object {
        const val PREFS = "demo"
        const val KEY_FALL_ON = "fall_on"
        const val KEY_DEV_MODE = "dev_mode"
        private const val HIT_COOLDOWN_MS = 2000L
        private const val CHECK_IN_WAIT_MS = 5 * 60 * 1000L
        private const val CHECK_IN_DELAY_MS = 3000L
        private const val PROBE_HEIGHT_DELAY_MS = 2500L

        private const val ACTION_START = "watchout.START"
        private const val ACTION_STOP = "watchout.STOP"
        private const val ACTION_SEND = "watchout.SEND"
        private const val ACTION_TEST_FALL = "watchout.TEST_FALL"
        private const val ACTION_CANCEL_FALL = "watchout.CANCEL_FALL"
        private const val ACTION_FALL_RESULT = "watchout.FALL_RESULT"
        private const val ACTION_SAMSUNG_FALL = "watchout.SAMSUNG_FALL"
        private const val ACTION_SAMSUNG_CHECK = "watchout.SAMSUNG_CHECK"
        /** "쿵!" 보러 오기 뒤 이 시간 안에 갤럭시 낙상 감지가 오면 같은 넘어짐으로 본다 */
        private const val SAMSUNG_SAME_FALL_MS = 60_000L
        private const val EXTRA_CMD = "cmd"
        private const val EXTRA_JSON = "json"
        private const val CH_ONGOING = "ongoing"
        private const val CH_FALL = "fall"
        private const val NOTIFY_ONGOING = 1
        private const val NOTIFY_FALL = 2

        /** 감지 시작 (폰이 로봇카에 연결했을 때). 앱이 백그라운드면 안드로이드가 막을 수 있다 → 예외 */
        fun start(context: Context) {
            context.startForegroundService(Intent(context, WatchOutService::class.java).setAction(ACTION_START))
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, WatchOutService::class.java))
        }

        private fun request(context: Context, action: String, extra: Pair<String, String>? = null) {
            if (DemoState.connection == DemoState.Connection.OFF) return
            runCatching {
                context.startService(
                    Intent(context, WatchOutService::class.java).setAction(action).apply {
                        extra?.let { putExtra(it.first, it.second) }
                    },
                )
            }
        }

        fun send(context: Context, cmd: CarCommand) = request(context, ACTION_SEND, EXTRA_CMD to cmd.id)
        fun testFall(context: Context) = request(context, ACTION_TEST_FALL)
        fun cancelFall(context: Context) = request(context, ACTION_CANCEL_FALL)
        fun fallResult(context: Context, json: String) = request(context, ACTION_FALL_RESULT, EXTRA_JSON to json)

        /**
         * 갤럭시 워치 낙상 감지 → 로봇카 확인 요청 (#45). 감지 서비스가 돌고 있으면 서비스가 보내고,
         * 로봇카에 연결돼 있지 않으면 그래도 폰에 보낸다 (폰이 "로봇카 연결 안 됨"을 기록하고 알린다).
         */
        /** 갤럭시 낙상 감지 즉시: 로봇카가 보러 온다. 서비스가 꺼져 있으면(로봇카 연결 안 됨) 할 일이 없다 */
        fun samsungCheck(context: Context) {
            if (DemoState.connection != DemoState.Connection.OFF) request(context, ACTION_SAMSUNG_CHECK)
        }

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
            android.os.Handler(android.os.Looper.getMainLooper()).post {
                DemoState.log("🆘 갤럭시 워치 낙상 감지 → 폰에 알림 (로봇카 연결 안 됨)")
            }
        }
    }
}
