// 폰 ↔ 로봇카 MQTT 연결을 지키는 포그라운드 서비스 (#78·#126·#141·#164).
// 로봇카 상태·낙상 결과를 받아 CarHub·워치·RobotFallHandler에 넘기고, 워치·폰 명령과 낙상 의심을 로봇카로 보낸다.
// 순서: 서비스 시작/끝 → 로봇카에서 온 것(CarLink.Listener) → 로봇카로 보내기 → "보러 오기" 기다리기
//       → 연결 상태 알리기 → 폰 알림 → 밖에서 부르는 함수(companion).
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
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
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
import kotlinx.coroutines.launch

/**
 * 폰이 로봇카와 MQTT 연결을 유지하는 서비스 (앱 화면을 닫아도 돈다. 알림이 떠 있다).
 *
 * - 로봇카의 상태·낙상 확인 결과를 받아 [CarHub]와 워치에 알린다.
 * - 쓰러짐이 확정되면 [RobotFallHandler]가 보호자 앱 알림·문자·119 시뮬레이션을 한다 (#78).
 * - 워치가 보낸 명령·낙상 의심([WatchMessageListener])을 로봇카에 전달한다 ([forwardCommand]·[forwardFall]).
 * - 연결 문제는 따로 알리지 않는다 (#164). 예전(#138) "연결하지 못했어요" 알림은 앱을 꺼 둬도 자꾸 떠서 없앴다.
 *   연결 상태는 앱의 로봇카 탭에서 보고, 끊기면 [CarLink]가 스스로 다시 붙는다.
 * - 상시 알림은 안드로이드 규칙(포그라운드 서비스)이라 없앨 수 없다. 대신 글자를 고정하고 조용히 둔다 (#164).
 *   앱을 꺼도 이 서비스가 도는 이유: 워치의 낙상 의심을 폰이 받아 로봇카로 넘겨야 하기 때문이다.
 *
 * 워치는 로봇카와 직접 말하지 않는다. 로봇카와의 통신은 이 서비스 하나가 맡는다.
 */
class CarConnectionService : Service(), CarLink.Listener {

    // ── 상태 ──

    private var link: CarLink? = null
    private var car: CarInfo? = null

    /** 로봇카가 마지막으로 알려준 상태(state). "쿵!" 보러 오기를 보낼지 정할 때 쓴다 (#45) */
    @Volatile
    private var carState: String? = null

    /** 로봇카가 바빠서 기다리는 "보러 오기" (#141). 워치 메시지·로봇카 메시지 스레드가 같이 쓰므로 [CheckInQueue]가 잠근다 */
    private val checkInQueue = CheckInQueue(CHECK_IN_WAIT_MS)

    /** 차 프로그램이 살아 있나 (`online`, #126). 아직 모르면 null → 살아 있다고 본다 */
    @Volatile
    private var carOnline: Boolean? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /** 차마다 저장한 MQTT 아이디·비밀번호 (#189) */
    private val loginStore: CarLoginStore by lazy { PrefsCarLoginStore(this) }

    private val fallHandler: RobotFallHandler get() = (application as WatchOutApp).container.robotFallHandler

    // ── 서비스 시작·끝 ──

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        getSystemService(NotificationManager::class.java).apply {
            createNotificationChannel(NotificationChannel(CH_ONGOING, "로봇카 연결", NotificationManager.IMPORTANCE_LOW))
            createNotificationChannel(NotificationChannel(CH_FALL, "낙상 알림", NotificationManager.IMPORTANCE_HIGH))
            // 예전(#138) "로봇카 연결 문제" 알림과 채널은 지운다. 설정 화면에도 남지 않게 (#164)
            deleteNotificationChannel(OLD_CH_LINK)
            cancel(OLD_NOTIFY_LINK)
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
        val notification = ongoing(info?.name)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFY_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            startForeground(NOTIFY_ONGOING, notification)
        }
        if (info == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        // 처음 연결하거나, 다른 로봇카로 바꿨거나(id가 같아도 주소가 다르면 다른 차),
        // 같은 차를 다시 눌렀는데 지금 통하지 않는다 (#126)
        if (car?.key != info.key || CarHub.link.value.state != LinkState.CONNECTED) {
            link?.close()
            car = info
            CarHub.resetCarStatus()
            setState(LinkState.CONNECTING, "연결 중…")
            link = CarLink(info, this, loginStore.get(info.id)).also { it.connect() }
        }
        return START_NOT_STICKY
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
        super.onDestroy()
    }

    // ── 로봇카에서 온 것 (CarLink.Listener, 통신 스레드에서 불림) ──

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

    override fun onLoginRejected(hadLogin: Boolean) {
        // 아이디·비밀번호는 기록·로그에 남기지 않는다. 화면이 팝업을 띄운다 (#189)
        val prompt = if (hadLogin) LoginPrompt.WRONG else LoginPrompt.REQUIRED
        val message = if (hadLogin) LOGIN_WRONG else LOGIN_REQUIRED
        CarHub.log("🔒 ${car?.name} $message")
        setState(LinkState.ERROR, message, loginPrompt = prompt)
    }

    override fun onSendFailed(reason: String) {
        CarHub.log("⚠ 로봇카로 보내지 못했어요 ($reason)")
    }

    override fun onStatus(json: String) {
        val status = CarProtocol.parseStatus(json) ?: return
        carState = status.state
        CarHub.logCarStatus(status.message) // 로봇카가 하는 일을 아래 기록에도 남긴다 (#142)
        CarHub.carStatus.tryEmit(status) // 조종 중 "장애물 때문에 못 가요" (#205)
        PhoneBeacon.shared.onCarState(status.state) // 로봇카가 도착하면 폰 빛 신호도 끈다 (#148)
        sendWaitingCheckIn()
        if (carOnline == false) return // "차 프로그램 꺼짐" 경고를 덮어쓰지 않는다
        // 워치에도 로봇카 state를 넘긴다 → 로봇카가 도착하면 워치 빛 신호가 꺼진다 (#105)
        setState(LinkState.CONNECTED, status.message.ifEmpty { status.state }, carState = status.state)
    }

    override fun onFallResult(json: String) {
        val result = CarProtocol.parseFallResult(json) ?: return
        scope.launch {
            val checkIn = fallHandler.pendingSource(result.ts) == CarProtocol.SOURCE_CHECK
            // 보호자 알림·문자는 폰이 보낸다 (로봇카는 확인 결과와 사진만 보낸다)
            val outcome = fallHandler.onResult(result)
            if (checkIn && outcome == RobotFallOutcome.NotConfirmed) {
                // "쿵!" 보러 왔는데 괜찮았다 → 알림 없이 기록만 (#45)
                CarHub.log(CHECK_OK)
                sendFallResultToWatch(result, CHECK_OK)
                return@launch
            }
            if (outcome is RobotFallOutcome.Ignored) {
                CarHub.log("⚠ ${outcome.reason.message}")
                return@launch // 가짜·지난 결과는 워치에도 알리지 않는다
            }
            // 로봇카가 낙상 의심에 따라 사람에게 가서 확인을 마쳤다 → 이제 조이스틱으로 움직여 살펴볼 수 있다 (#205)
            CarHub.fallFound.value = System.currentTimeMillis()
            val (title, text) = when (outcome) {
                is RobotFallOutcome.Ignored -> return@launch // 위에서 이미 끝났다 (when이 모든 경우를 다루게)
                RobotFallOutcome.NotConfirmed -> "쓰러진 모습이 보이지 않았어요" to "보호자에게 알리지 않았어요"
                RobotFallOutcome.NotSignedIn -> "쓰러짐 확인 — 로그인이 필요해요" to
                    "로그인하지 않아 보호자에게 알리지 못했어요. 앱에서 로그인해 주세요"
                is RobotFallOutcome.Notified -> "쓰러짐 확인 → 보호자에게 알렸어요" to describe(outcome)
            }
            CarHub.log("📨 $title")
            notifyFall(title, text)
            sendFallResultToWatch(result, title)
        }
    }

    /** 낙상 결과를 워치 화면에 보낼 한 줄([message])로 바꿔 넘긴다. 사진은 워치로 보내지 않는다 */
    private suspend fun sendFallResultToWatch(result: FallResult, message: String) {
        val forWatch = result.copy(message = message, photoB64 = null)
        WatchBridge.send(this, WatchLink.MSG_FALL_RESULT, CarProtocol.fallResultForWatch(forWatch))
    }

    /** "앱 알림 ✓ · 문자 2명 · 🚑 119 연락(시뮬레이션)" 같은 한 줄 */
    private fun describe(o: RobotFallOutcome.Notified): String {
        val app = if (o.alertSaved) "앱 알림 ✓" else "앱 알림 실패"
        val sms = if (o.noSmsPermission) "문자 권한 없음" else "문자 ${o.smsSent}명"
        return "$app · $sms · 🚑 119 연락(시뮬레이션, 실제로 연락하지 않음)"
    }

    // ── 로봇카로 보내기 ──

    /**
     * 워치·채팅에서 온 메시지를 로봇카로 보낸다. 연결돼 있지 않으면 false.
     * 화면 상태만 보지 않고 MQTT 연결도 확인한다 → 조용히 버리면서 "보냈어요"라고 하지 않는다 (#126)
     */
    private fun send(topicOf: (String) -> String, json: String): Boolean {
        val c = car ?: return false
        if (CarHub.link.value.state != LinkState.CONNECTED) return false
        return link?.send(topicOf(c.id), json) ?: false
    }

    /** 낙상 의심(보러 오기 포함)을 로봇카로. 보내기 전에 기억해 둔다 → 이 낙상 의심과 맞는 로봇카 결과만 받는다 */
    private fun sendFall(json: String): Boolean {
        fallHandler.onFallForwarded(json)
        return send(CarProtocol::fallTopic, json)
    }

    // ── "보러 오기" 기다리기 (#141) ──

    /** 기다리던 "보러 오기"가 있고 로봇카가 한가해졌으면 지금 보낸다 (#141) */
    private fun sendWaitingCheckIn() {
        val json = checkInQueue.onCarState(carState, System.currentTimeMillis()) ?: return
        val sent = sendFall(json)
        CarHub.log(if (sent) "🐶 로봇카가 일을 마쳐서 이제 보러 가요" else "🐶 보러 오기를 보내지 못했어요 (로봇카 연결 안 됨)")
    }

    /** 로봇카가 바쁘면 "보러 오기"를 [CheckInQueue]에 넣고, 2분 뒤에도 남아 있으면 버렸다고 남긴다 */
    private fun holdCheckIn(json: String) {
        checkInQueue.hold(json, System.currentTimeMillis())
        scope.launch {
            delay(CHECK_IN_WAIT_MS + 500)
            if (checkInQueue.expire(System.currentTimeMillis())) CarHub.log("🐶 로봇카가 2분 동안 바빠서 보러 가지 않았어요")
        }
    }

    // ── 연결 상태 알리기 ──

    /** [carState]: 로봇카가 보낸 status의 state. 로봇카 메시지가 아닌 연결·끊김 때는 null */
    private fun setState(
        state: LinkState,
        message: String,
        carState: String? = null,
        loginPrompt: LoginPrompt? = null,
    ) {
        CarHub.link.update { CarLinkState(state, car, message, carState, loginPrompt) }
        WatchBridge.publishStatus(this, CarHub.link.value)
        // 상시 알림은 고쳐 쓰지 않는다 (#164): 다시 연결을 시도할 때마다 바뀌어 시끄러웠다. 상태는 앱 화면에서 본다
    }

    // ── 폰 알림 ──

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    /**
     * 상시 알림 (포그라운드 서비스라 안드로이드가 꼭 띄우게 한다). 글자는 연결할 때 한 번만 정하고 고쳐 쓰지 않는다.
     * 소리·진동 없음(IMPORTANCE_LOW), 다시 올려도 알리지 않음(setOnlyAlertOnce) (#164)
     */
    private fun ongoing(carName: String?): Notification = Notification.Builder(this, CH_ONGOING)
        .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
        .setContentTitle("WatchOut 로봇카")
        .setContentText("${carName ?: "로봇카"} 연결을 지키는 중 · 자세한 상태는 앱에서")
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setContentIntent(openApp())
        .build()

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
        // ── 알림 채널·번호, Intent 키 ──
        private const val CH_ONGOING = "car"
        private const val CH_FALL = "fall"
        private const val NOTIFY_ONGOING = 1
        private const val NOTIFY_FALL = 2

        /** 예전(#138) 연결 문제 알림. 기능은 없앴고, 폰에 남아 있으면 지운다 (#164) */
        private const val OLD_NOTIFY_LINK = 3
        private const val OLD_CH_LINK = "car_trouble"
        private const val EXTRA_ID = "id"
        private const val EXTRA_NAME = "name"
        private const val EXTRA_HOST = "host"
        private const val EXTRA_PORT = "port"

        // ── 문구·시간 ──

        /** 브로커와는 통하는데 차 프로그램이 꺼져 있을 때 (유언 online:false, #126) */
        const val CAR_OFFLINE = "로봇카 프로그램이 꺼져 있어요 · 켜지면 자동으로 이어져요"

        /** 차가 비밀번호를 요구할 때 / 저장한 비밀번호가 틀렸을 때 (#189) */
        const val LOGIN_REQUIRED = "로봇카 비밀번호가 필요해요"
        const val LOGIN_WRONG = "로봇카 아이디·비밀번호가 맞지 않아요"

        /** "쿵!" 보러 왔는데 괜찮았을 때 남기는 기록 (#45) */
        const val CHECK_OK = "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요"

        /** 로봇카가 바쁠 때 "보러 오기"를 기다리는 시간 ([CheckInQueue]) */
        private const val CHECK_IN_WAIT_MS = CheckInQueue.DEFAULT_WAIT_MS

        // ── 밖에서 부르는 함수 (화면·워치 리스너·폰 명령) ──

        @Volatile
        private var instance: CarConnectionService? = null

        fun connect(context: Context, car: CarInfo) {
            context.startForegroundService(carIntent(context, car))
        }

        /** 이 로봇카에 연결하라는 요청 (화면의 연결·다시 시도가 같이 쓴다) */
        private fun carIntent(context: Context, car: CarInfo): Intent =
            Intent(context, CarConnectionService::class.java)
                .putExtra(EXTRA_ID, car.id).putExtra(EXTRA_NAME, car.name)
                .putExtra(EXTRA_HOST, car.host).putExtra(EXTRA_PORT, car.port)

        fun disconnect(context: Context) {
            context.stopService(Intent(context, CarConnectionService::class.java))
        }

        /**
         * 조이스틱 조종(drive, #205)을 로봇카로. 1초에 여러 번 보내므로 QoS 0이고, 기록·워치 빛 신호는 건드리지 않는다.
         * 연결돼 있지 않으면 false.
         */
        fun forwardDrive(json: String): Boolean {
            val service = instance ?: return false
            val c = service.car ?: return false
            if (CarHub.link.value.state != LinkState.CONNECTED) return false
            return service.link?.sendFast(CarProtocol.cmdTopic(c.id), json) ?: false
        }

        /** 워치가 보낸 명령을 로봇카로 */
        fun forwardCommand(json: String): ForwardResult {
            val service = instance ?: return ForwardResult.NOT_CONNECTED
            return if (service.send(CarProtocol::cmdTopic, json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
        }

        /**
         * 워치가 보낸 낙상 의심을 로봇카로. 폰에도 알린다.
         * "보러 오기"(source "check", #45·#141)는 로봇카가 한가할 때만 보낸다. 바쁘면 2분까지 기다렸다가 한가해지면 보낸다
         * ([CheckInQueue]). 폰 알림은 띄우지 않는다.
         */
        fun forwardFall(json: String): ForwardResult {
            val service = instance ?: return ForwardResult.NOT_CONNECTED
            if (CarProtocol.isCheckIn(json)) {
                if (!CarProtocol.isCarFree(service.carState)) {
                    service.holdCheckIn(json)
                    return ForwardResult.BUSY
                }
                return if (service.sendFall(json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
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
            return if (service.sendFall(json)) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
        }
    }
}

/** 워치 명령을 로봇카로 보낸 결과 */
enum class ForwardResult {
    SENT,
    NOT_CONNECTED,

    /** "보러 오기"인데 로봇카가 하던 일이 있어서 아직 보내지 않았다 (2분까지 기다렸다가 한가해지면 보낸다) */
    BUSY,
}
