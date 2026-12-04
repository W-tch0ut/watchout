package com.watchout.mobile.car

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.LinkState
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.WatchLink
import com.watchout.mobile.MainActivity
import com.watchout.mobile.WatchOutApp
import com.watchout.mobile.emergency.RobotFallHandler
import com.watchout.mobile.emergency.RobotFallOutcome
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * 폰이 로봇카와 MQTT 연결을 유지하는 서비스 (앱 화면을 닫아도 돈다. 알림이 떠 있다).
 *
 * - 로봇카의 상태·낙상 확인 결과를 받아 [CarHub]와 워치에 알린다.
 * - 쓰러짐이 확정되면 [RobotFallHandler]가 보호자 앱 알림·문자·119 시뮬레이션을 한다 (#78).
 * - 워치가 보낸 명령·낙상 의심([WatchMessageListener])을 로봇카에 전달한다 ([forward]).
 * - 20초 넘게 연결이 안 되면 "연결하지 못했어요 · [다시 시도]" 알림을 띄운다 ([LinkTrouble], #138).
 *
 * 워치는 로봇카와 직접 말하지 않는다. 로봇카와의 통신은 이 서비스 하나가 맡는다.
 */
class CarConnectionService : Service(), CarLink.Listener {

    private var link: CarLink? = null
    private var car: CarInfo? = null

    /** 로봇카가 마지막으로 알려준 상태(state). "쿵!" 보러 오기를 보낼지 정할 때 쓴다 (#45) */
    @Volatile
    private var carState: String? = null

    /** 차 프로그램이 살아 있나 (`online`, #126). 아직 모르면 null → 살아 있다고 본다 */
    @Volatile
    private var carOnline: Boolean? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /** 연결 실패 알림을 언제 띄울지 (#138). 통신 스레드·메인 스레드가 같이 부르므로 [onTrouble]로만 쓴다 */
    private val trouble = LinkTrouble()
    private val fallHandler: RobotFallHandler get() = (application as WatchOutApp).container.robotFallHandler

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        getSystemService(NotificationManager::class.java).apply {
            createNotificationChannel(NotificationChannel(CH_ONGOING, "로봇카 연결", NotificationManager.IMPORTANCE_LOW))
            createNotificationChannel(NotificationChannel(CH_FALL, "낙상 알림", NotificationManager.IMPORTANCE_HIGH))
            createNotificationChannel(NotificationChannel(CH_LINK, "로봇카 연결 문제", NotificationManager.IMPORTANCE_HIGH))
        }
        // 연결이 계속 안 되는지 5초마다 본다 (상태가 바뀌지 않아도 시간이 지나면 알려야 해서)
        scope.launch {
            while (isActive) {
                delay(TROUBLE_CHECK_MS)
                onTrouble { check(it) }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val info = intent?.let {
            CarInfo(
                it.getStringExtra(EXTRA_ID) ?: return@let null,
                it.getStringExtra(EXTRA_NAME) ?: "로봇카",
                it.getStringExtra(EXTRA_HOST) ?: return@let null,
                it.getIntExtra(EXTRA_PORT, 1883),
            )
        }
        val notification = ongoing("${info?.name ?: "로봇카"}에 연결 중…")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFY_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            startForeground(NOTIFY_ONGOING, notification)
        }
        if (info == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        // 알림의 [다시 시도] (#138): 알림을 지우고 아래에서 연결을 새로 만든다
        if (intent?.action == ACTION_RETRY) onTrouble { onRetry(it) }
        // 처음 연결하거나, 다른 로봇카로 바꿨거나(id가 같아도 주소가 다르면 다른 차),
        // 같은 차를 다시 눌렀는데 지금 통하지 않는다 (#126)
        if (car?.key != info.key || CarHub.link.value.state != LinkState.CONNECTED) {
            link?.close()
            car = info
            CarHub.resetCarStatus()
            setState(LinkState.CONNECTING, "연결 중…")
            link = CarLink(info, this).also { it.connect() }
        }
        return START_NOT_STICKY
    }

    /**
     * 워치·채팅에서 온 메시지를 로봇카로 보낸다. 연결돼 있지 않으면 false.
     * 화면 상태만 보지 않고 MQTT 연결도 확인한다 → 조용히 버리면서 "보냈어요"라고 하지 않는다 (#126)
     */
    private fun send(topicOf: (String) -> String, json: String): Boolean {
        val c = car ?: return false
        if (CarHub.link.value.state != LinkState.CONNECTED) return false
        return link?.send(topicOf(c.id), json) ?: false
    }

    // ---------- 로봇카 (CarLink.Listener, 통신 스레드에서 불림) ----------

    override fun onConnected() {
        carOnline = null // 차가 붙여 둔 online(retained)이 곧 다시 온다
        setState(LinkState.CONNECTED, "연결됨")
        CarHub.log("🔗 ${car?.name} 연결")
    }

    override fun onDisconnected(reason: String) {
        // 잘 되다가 끊겼을 때만 기록에 남긴다 (다시 연결 시도마다 쌓이지 않게)
        if (CarHub.link.value.state == LinkState.CONNECTED) CarHub.log("⚠ ${car?.name} $reason")
        setState(LinkState.ERROR, reason)
    }

    override fun onCarOnline(online: Boolean) {
        val before = carOnline
        carOnline = online
        when {
            online && before == false -> {
                CarHub.log("🔗 ${car?.name} 프로그램이 다시 켜졌어요")
                setState(LinkState.CONNECTED, "연결됨")
            }
            online -> Unit // 접속 직후 받는 "살아 있어요" — 이미 연결됨으로 보이고 있다
            before != false -> {
                CarHub.log("⚠ ${car?.name} $CAR_OFFLINE")
                setState(LinkState.ERROR, CAR_OFFLINE)
            }
        }
    }

    override fun onSendFailed(reason: String) {
        CarHub.log("⚠ 로봇카로 보내지 못했어요 ($reason)")
    }

    override fun onStatus(json: String) {
        val status = CarProtocol.parseStatus(json) ?: return
        carState = status.state
        CarHub.logCarStatus(status.message) // 로봇카가 하는 일을 아래 기록에도 남긴다 (#142)
        PhoneBeacon.shared.onCarState(status.state) // 로봇카가 도착하면 폰 빛 신호도 끈다 (#148)
        if (carOnline == false) return // "차 프로그램 꺼짐" 경고를 덮어쓰지 않는다
        // 워치에도 로봇카 state를 넘긴다 → 로봇카가 도착하면 워치 빛 신호가 꺼진다 (#105)
        setState(LinkState.CONNECTED, status.message.ifEmpty { status.state }, carState = status.state)
    }

    override fun onFallResult(json: String) {
        val result = CarProtocol.parseFallResult(json) ?: return
        scope.launch {
            val checkIn = fallHandler.pendingSource() == CarProtocol.SOURCE_CHECK
            // 보호자 알림·문자는 폰이 보낸다 (로봇카는 확인 결과와 사진만 보낸다)
            val outcome = fallHandler.onResult(result)
            if (checkIn && outcome == RobotFallOutcome.NotConfirmed) {
                // "쿵!" 보러 왔는데 괜찮았다 → 알림 없이 기록만 (#45)
                CarHub.log(CHECK_OK)
                val forWatch = result.copy(message = CHECK_OK, photoB64 = null)
                WatchBridge.send(this@CarConnectionService, WatchLink.MSG_FALL_RESULT, CarProtocol.fallResultForWatch(forWatch))
                return@launch
            }
            val (title, text) = when (outcome) {
                is RobotFallOutcome.Ignored -> {
                    CarHub.log("⚠ ${outcome.reason.message}")
                    return@launch // 가짜·지난 결과는 워치에도 알리지 않는다
                }
                RobotFallOutcome.NotConfirmed -> "쓰러진 모습이 보이지 않았어요" to "보호자에게 알리지 않았어요"
                RobotFallOutcome.NotSignedIn -> "쓰러짐 확인 — 로그인이 필요해요" to
                    "로그인하지 않아 보호자에게 알리지 못했어요. 앱에서 로그인해 주세요"
                is RobotFallOutcome.Notified -> "쓰러짐 확인 → 보호자에게 알렸어요" to describe(outcome)
            }
            CarHub.log("📨 $title")
            notifyFall(title, text)
            val forWatch = result.copy(message = title, photoB64 = null)
            WatchBridge.send(this@CarConnectionService, WatchLink.MSG_FALL_RESULT, CarProtocol.fallResultForWatch(forWatch))
        }
    }

    /** "앱 알림 ✓ · 문자 2명 · 🚑 119 연락(시뮬레이션)" 같은 한 줄 */
    private fun describe(o: RobotFallOutcome.Notified): String {
        val app = if (o.alertSaved) "앱 알림 ✓" else "앱 알림 실패"
        val sms = if (o.noSmsPermission) "문자 권한 없음" else "문자 ${o.smsSent}명"
        return "$app · $sms · 🚑 119 연락(시뮬레이션, 실제로 연락하지 않음)"
    }

    /** [carState]: 로봇카가 보낸 status의 state. 로봇카 메시지가 아닌 연결·끊김 때는 null */
    private fun setState(state: LinkState, message: String, carState: String? = null) {
        CarHub.link.update { CarLinkState(state, car, message, carState) }
        WatchBridge.publishStatus(this, CarHub.link.value)
        onTrouble { onState(state, it) }
        val text = when (state) {
            LinkState.CONNECTED -> "${car?.name} 연결됨 · $message"
            LinkState.ERROR -> "연결 끊김: $message"
            else -> message
        }
        getSystemService(NotificationManager::class.java).notify(NOTIFY_ONGOING, ongoing(text))
    }

    /** [LinkTrouble]에 묻고 그 답대로 연결 실패 알림을 띄우거나 지운다 */
    @Synchronized
    private fun onTrouble(ask: LinkTrouble.(Long) -> LinkTrouble.Action) {
        val nm = getSystemService(NotificationManager::class.java)
        when (trouble.ask(SystemClock.elapsedRealtime())) {
            LinkTrouble.Action.SHOW -> nm.notify(NOTIFY_LINK, troubleNotification())
            LinkTrouble.Action.HIDE -> nm.cancel(NOTIFY_LINK)
            LinkTrouble.Action.NONE -> Unit
        }
    }

    override fun onDestroy() {
        instance = null
        link?.close()
        link = null
        car = null
        CarHub.link.value = CarLinkState()
        WatchBridge.publishStatus(this, CarHub.link.value)
        CarHub.log("⏹ 로봇카 연결 끊음")
        scope.cancel()
        getSystemService(NotificationManager::class.java).cancel(NOTIFY_LINK) // 연결을 끊었으면 실패 알림도 필요 없다
        super.onDestroy()
    }

    // ---------- 알림 ----------

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun ongoing(text: String): Notification = Notification.Builder(this, CH_ONGOING)
        .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
        .setContentTitle("WatchOut 로봇카")
        .setContentText(text)
        .setOngoing(true)
        .setContentIntent(openApp())
        .build()

    /**
     * "로봇카에 연결하지 못했어요" (#138). [다시 시도]를 누르면 같은 로봇카로 연결을 새로 만든다.
     * 그동안에도 [CarLink]는 5초마다 스스로 다시 시도한다.
     */
    private fun troubleNotification(): Notification {
        val c = car
        val text = "로봇카${c?.let { "(${it.name})" }.orEmpty()}가 켜져 있고 폰과 같은 Wi-Fi인지 확인한 뒤 " +
            "[다시 시도]를 눌러 주세요. (그동안에도 자동으로 다시 연결해 보고 있어요)"
        val b = Notification.Builder(this, CH_LINK)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle("로봇카에 연결하지 못했어요")
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(openApp())
            .setOnlyAlertOnce(true)
        if (c != null) {
            val retry = PendingIntent.getForegroundService(
                this, REQ_RETRY, carIntent(this, c).setAction(ACTION_RETRY),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            b.addAction(Notification.Action.Builder(null, "다시 시도", retry).build())
        }
        return b.build()
    }

    /** 낙상 의심·결과를 폰에도 알린다 (보호자 알림·문자는 폰이 보낸다, #78) */
    fun notifyFall(title: String, text: String) {
        getSystemService(NotificationManager::class.java).notify(
            NOTIFY_FALL,
            Notification.Builder(this, CH_FALL)
                .setSmallIcon(android.R.drawable.stat_sys_warning)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(Notification.BigTextStyle().bigText(text)) // 긴 안내도 펼쳐서 보이게
                .setCategory(Notification.CATEGORY_ALARM)
                .setContentIntent(openApp())
                .setAutoCancel(true)
                .build(),
        )
    }

    companion object {
        private const val CH_ONGOING = "car"
        private const val CH_FALL = "fall"
        private const val NOTIFY_ONGOING = 1
        private const val NOTIFY_FALL = 2
        private const val NOTIFY_LINK = 3
        private const val CH_LINK = "car_trouble"
        private const val REQ_RETRY = 1
        private const val ACTION_RETRY = "com.watchout.mobile.car.RETRY"
        private const val TROUBLE_CHECK_MS = 5_000L
        private const val EXTRA_ID = "id"
        private const val EXTRA_NAME = "name"
        private const val EXTRA_HOST = "host"
        private const val EXTRA_PORT = "port"

        @Volatile
        private var instance: CarConnectionService? = null

        fun connect(context: Context, car: CarInfo) {
            context.startForegroundService(carIntent(context, car))
        }

        /** 이 로봇카에 연결하라는 요청 (화면의 연결·다시 시도, 알림의 [다시 시도]가 같이 쓴다) */
        private fun carIntent(context: Context, car: CarInfo): Intent =
            Intent(context, CarConnectionService::class.java)
                .putExtra(EXTRA_ID, car.id).putExtra(EXTRA_NAME, car.name)
                .putExtra(EXTRA_HOST, car.host).putExtra(EXTRA_PORT, car.port)

        fun disconnect(context: Context) {
            context.stopService(Intent(context, CarConnectionService::class.java))
        }

        /** 워치가 보낸 명령을 로봇카로 */
        fun forwardCommand(json: String): ForwardResult {
            val service = instance ?: return ForwardResult.NOT_CONNECTED
            return if (service.send(CarProtocol::cmdTopic, json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
        }

        /** 브로커와는 통하는데 차 프로그램이 꺼져 있을 때 (유언 online:false, #126) */
        const val CAR_OFFLINE = "로봇카 프로그램이 꺼져 있어요 · 켜지면 자동으로 이어져요"

        /** "쿵!" 보러 왔는데 괜찮았을 때 남기는 기록 (#45) */
        const val CHECK_OK = "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요"

        /**
         * 워치가 보낸 낙상 의심을 로봇카로. 폰에도 알린다.
         * "쿵!" 보러 오기(source "check", #45)는 로봇카가 한가할 때만 보내고, 폰 알림은 띄우지 않는다.
         */
        fun forwardFall(json: String): ForwardResult {
            val service = instance ?: return ForwardResult.NOT_CONNECTED
            if (CarProtocol.isCheckIn(json)) {
                if (!CarProtocol.isCarFree(service.carState)) return ForwardResult.BUSY
                service.fallHandler.onFallForwarded(json)
                return if (service.send(CarProtocol::fallTopic, json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
            }
            val samsung = CarProtocol.parseFallSuspected(json)?.source == SamsungFallWatcher.SOURCE
            service.notifyFall(
                "⚠ 낙상 의심",
                if (samsung) {
                    "갤럭시 워치 낙상 감지에 30초간 응답이 없어요. 로봇카가 확인하러 가요"
                } else {
                    "워치가 충격을 감지했고 10초간 응답이 없어요. 로봇카가 확인하러 가요"
                },
            )
            // 보내기 전에 기억해 둔다 → 이 낙상 의심과 맞는 로봇카 결과만 받는다
            service.fallHandler.onFallForwarded(json)
            return if (service.send(CarProtocol::fallTopic, json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
        }
    }
}

/** 워치 명령을 로봇카로 보낸 결과 */
enum class ForwardResult {
    SENT,
    NOT_CONNECTED,

    /** "쿵!" 보러 오기인데 로봇카가 하던 일이 있어서 보내지 않았다 */
    BUSY,
}
