// 폰 ↔ 로봇카 MQTT 연결을 지키는 포그라운드 서비스 (#78·#126·#141·#164).
// 로봇카 상태·낙상 결과를 받아 CarHub·워치·RobotFallHandler에 넘기고, 워치·폰 명령과 낙상 의심을 로봇카로 보낸다.
// 마지막 로봇카를 기억해 죽었다 살아나도·폰을 다시 켜도 다시 붙는다 (#216). 낙상을 어떻게 다룰지는 FallRouter가 정한다.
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
import android.os.PowerManager
import android.util.Log
import com.watchout.command.RobotCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json
import com.watchout.gesture.LinkState
import com.watchout.gesture.WatchLink
import com.watchout.mobile.AppContainer
import com.watchout.mobile.MainActivity
import com.watchout.mobile.WatchOutApp
import com.watchout.mobile.alert.EmergencyAlert
import com.watchout.mobile.emergency.FallNotifier
import com.watchout.mobile.emergency.FallRouter
import com.watchout.mobile.emergency.RobotFallHandler
import com.watchout.mobile.emergency.SituationCloseWatch
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.getAndUpdate
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/**
 * 폰이 로봇카와 MQTT 연결을 유지하는 서비스 (앱 화면을 닫아도 돈다. 알림이 떠 있다).
 *
 * - 로봇카의 상태·낙상 확인 결과를 받아 [CarHub]와 워치에 알린다.
 * - 쓰러짐이 확정되면 [RobotFallHandler]가 보호자 앱 알림·문자·119 시뮬레이션을 한다 (#78).
 * - 워치가 보낸 명령·낙상 의심([WatchMessageListener])을 로봇카에 전달한다 ([forwardCommand]·[forwardFall]).
 *   낙상 의심을 보낼지·기다릴지와 폰 알림·워치 결과 문구는 [FallRouter]가 정한다 (#216). 못 보냈으면 "확인하러 가요"
 *   대신 "연결되지 않아 확인하러 못 가요"를 알린다. 서비스가 꺼져 있어도 [forwardFall]이 그렇게 알린다.
 * - **다시 살아난다 (#216).** 연결한 차를 [LastCarStore]에 기억한다. 안드로이드가 서비스를 죽이면 START_STICKY로
 *   다시 살아나 같은 차에 붙고, 폰을 다시 켜면 [CarBootReceiver]가 켠다. 사용자가 [연결 끊기]를 누를 때만 잊는다.
 *   로그아웃해도 끄지 않는다: 로봇카 연결은 계정이 아니라 폰에 딸린 것이고, 로그인하지 않아도 로봇카는 확인하러 간다.
 * - 연결 문제는 따로 알리지 않는다 (#164). 예전(#138) "연결하지 못했어요" 알림은 앱을 꺼 둬도 자꾸 떠서 없앴다.
 *   연결 상태는 앱의 로봇카 탭에서 보고, 끊기면 [CarLink]가 스스로 다시 붙는다.
 * - **로봇카가 일하는 동안만 폰을 깨워 둔다 (#260, [BusyWakeHold]).** 화면이 꺼진 폰이 잠들면 1초 확인 편지가 멈추고,
 *   차는 8초(#298) 뒤 "폰과 끊김"으로 하던 일을 멈춘다. 차가 움직이는 동안(status가 한가하지 않음)과 명령을 보낸 직후만
 *   부분 wakelock을 쥐고, 한가해지거나 끊기면 놓는다. 쥐는 시간에 상한이 있다.
 * - 워치에는 연결 상태가 **정말 바뀌었을 때만** 알린다 (#260, [CarLinkState.changedForWatch]). 차가 꺼진 밤에
 *   다시 연결을 시도할 때마다 급한 Data Layer 동기화로 폰·워치를 깨우지 않게.
 * - 상시 알림은 안드로이드 규칙(포그라운드 서비스)이라 없앨 수 없다. 대신 글자를 고정하고 조용히 둔다 (#164).
 *   앱을 꺼도 이 서비스가 도는 이유: 워치의 낙상 의심을 폰이 받아 로봇카로 넘겨야 하기 때문이다.
 *
 * 워치는 로봇카와 직접 말하지 않는다. 로봇카와의 통신은 이 서비스 하나가 맡는다.
 */
class CarConnectionService : Service(), CarLink.Listener {

    // ── 상태 ──

    // 통신 스레드·워치 리스너·화면이 같이 읽는다 (#216)
    @Volatile
    private var link: CarLink? = null

    @Volatile
    private var car: CarInfo? = null

    /** 차 프로그램이 살아 있나 (`online`, #126). 아직 모르면 null → 살아 있다고 본다 */
    @Volatile
    private var carOnline: Boolean? = null

    /** 로봇카가 주인 앞인가 (차 `at_owner`, retained, #297). 연결·끊김마다 잊고, 다시 붙으면 차가 붙여 둔 값이 온다 */
    @Volatile
    private var carAtOwner = false
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    /** 로봇카를 맡는 동안 [busyHold]를 이어 쥐는 일 (서비스가 끝나면 멈춤) */
    private var keepAwakeJob: kotlinx.coroutines.Job? = null

    /** 차마다 저장한 MQTT 아이디·비밀번호 (#189) */
    private val loginStore: CarLoginStore by lazy { PrefsCarLoginStore(this) }

    /** 로봇카가 일하는 중이면 새 명령을 막는다 (2026-12-15) */
    val busyGate = CarBusyGate()

    private val container: AppContainer get() = (application as WatchOutApp).container

    /** 낙상 의심·결과의 길잡이 (보러 오기 기다림 포함, #141·#216). 앱에 하나라 서비스가 다시 켜져도 이어진다 */
    private val router: FallRouter get() = container.fallRouter

    /**
     * 로봇카가 일하는 동안 CPU를 깨워 두고(#260) 와이파이 절전도 끈다(#298, [WifiAwake]).
     * 확인 편지가 멈추거나 늦게 닿아 차가 스스로 서지 않게
     */
    private val busyHold: BusyWakeHold by lazy {
        val lock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "WatchOut:carBusy")
            .apply { setReferenceCounted(false) }
        val wifiAwake = WifiAwake(this)
        BusyWakeHold(
            acquire = { ms ->
                lock.acquire(ms)
                wifiAwake.hold(ms)
            },
            release = {
                if (lock.isHeld) lock.release()
                wifiAwake.release()
            },
        )
    }

    // ── 서비스 시작·끝 ──

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        getSystemService(NotificationManager::class.java).apply {
            createNotificationChannel(NotificationChannel(CH_ONGOING, "로봇카 연결", NotificationManager.IMPORTANCE_LOW))
            // 예전(#138) "로봇카 연결 문제" 알림과 채널은 지운다. 설정 화면에도 남지 않게 (#164)
            deleteNotificationChannel(OLD_CH_LINK)
            cancel(OLD_NOTIFY_LINK)
        }
        FallNotifier.createChannel(this)
        scope.launch { watchSituationClose() }
    }

    /**
     * 보호자가 내 알림에 [상황 종료]·[직접 신고]를 누르면 로봇카에 "팔 접고 집으로"를 보낸다 (#275).
     * 보호자는 로봇카에 직접 닿지 않으므로(차는 집 와이파이 안) 환자 폰이 대신 보낸다.
     * 로그인한 내 알림을 듣고, 읽을 수 없으면(끊김·로그아웃) 잠시 뒤 다시 듣는다.
     */
    private suspend fun watchSituationClose() {
        val watch = container.situationCloseWatch
        container.authRepository.currentUser.map { it?.uid }.distinctUntilChanged().collectLatest { uid ->
            if (uid == null) return@collectLatest
            while (true) {
                try {
                    container.alertRepository.observe(uid).collect { alerts ->
                        watch.take(alerts, System.currentTimeMillis()).forEach(::onSituationClosed)
                    }
                } catch (ce: CancellationException) {
                    throw ce
                } catch (e: Exception) {
                    Log.w(TAG, "알림을 듣지 못했어요: ${e.javaClass.simpleName}")
                }
                delay(CLOSE_WATCH_RETRY_MS)
            }
        }
    }

    private fun onSituationClosed(alert: EmergencyAlert) {
        val json = CarProtocol.command(RobotCommand.GoHomeFoldArm, CarProtocol.SOURCE_GUARDIAN, null, System.currentTimeMillis())
        val sent = send(CarProtocol::cmdTopic, json)
        CarHub.log(SituationCloseWatch.log(alert, sent))
        container.fallAlarm.onClosedByGuardian(alert.id) // 보호자가 끝냈으면 환자 폰의 🆘 낙상 화면도 닫는다
        SituationCloseWatch.notice(alert)?.let { FallNotifier.show(this, it) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val requested = intent?.let {
            CarInfo(
                it.getStringExtra(EXTRA_ID) ?: return@let null,
                it.getStringExtra(EXTRA_NAME) ?: "로봇카",
                it.getStringExtra(EXTRA_HOST) ?: return@let null,
                it.getIntExtra(EXTRA_PORT, 1883),
            )
        }
        // 화면에서 고른 차가 없으면(안드로이드가 다시 살렸을 때 intent가 null, 부팅·워치 낙상의 resume) 마지막 차 (#216)
        val info = requested ?: container.lastCarStore.get()
        goForeground(info?.name)
        if (info == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (requested != null) container.lastCarStore.save(requested)
        // 로봇카를 맡는 동안 내내 폰 CPU·와이파이를 깨워 둔다 (2026-12-17 사용자 결정: 화면이 꺼져도 안 끊기게)
        if (keepAwakeJob == null) {
            keepAwakeJob = scope.launch {
                while (true) {
                    busyHold.keepAwake()
                    delay(BusyWakeHold.STAY_RENEW_MS)
                }
            }
        }
        // 처음 연결하거나, 다른 로봇카로 바꿨거나(id가 같아도 주소가 다르면 다른 차),
        // 같은 차를 다시 눌렀는데 지금 통하지 않는다 (#126)
        if (car?.key != info.key || CarHub.link.value.state != LinkState.CONNECTED) {
            link?.close()
            car = info
            CarHub.resetCarStatus()
            setState(LinkState.CONNECTING, "연결 중…")
            // 오래 못 붙으면 같은 차를 방송으로 다시 찾는다 (공유기를 다시 켜 IP가 바뀐 때, #260)
            link = CarLink(info, this, loginStore.get(info.id), finder = WifiCarFinder(this)).also { it.connect() }
        }
        // 안드로이드가 메모리 때문에 죽여도 다시 살린다 (intent는 null로 온다 → 마지막 차)
        return START_STICKY
    }

    /**
     * 포그라운드로 올린다. 다시 살아난 때 등 안드로이드가 막으면(12+ 뒤에서 시작 제한) 그래도 연결은 해 본다:
     * 포그라운드가 아니면 언젠가 다시 멈추겠지만, 그 사이 온 낙상은 로봇카로 넘길 수 있다.
     */
    private fun goForeground(carName: String?) {
        val notification = ongoing(carName)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIFY_ONGOING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
            } else {
                startForeground(NOTIFY_ONGOING, notification)
            }
        } catch (e: Exception) {
            Log.w(TAG, "포그라운드로 올리지 못했어요: ${e.javaClass.simpleName}")
        }
    }

    override fun onDestroy() {
        instance = null
        link?.close()
        link = null
        car = null
        keepAwakeJob?.cancel()
        keepAwakeJob = null
        busyHold.stop()
        router.onCarGone()
        CarHub.link.value = CarLinkState()
        WatchBridge.publishStatus(this, CarHub.link.value)
        CarHub.log("⏹ 로봇카 연결 끊음")
        scope.cancel()
        super.onDestroy()
    }

    // ── 로봇카에서 온 것 (CarLink.Listener, 통신 스레드에서 불림) ──

    override fun onConnected() {
        carOnline = null // 차가 붙여 둔 online(retained)이 곧 다시 온다
        carAtOwner = false // 차가 붙여 둔 at_owner(retained)도 곧 다시 온다 (#297)
        // 끊긴 동안의 로봇카 상태는 모른다 → 지난 "moving"으로 보러 오기를 2분 기다리다 버리지 않게 (#260)
        router.onCarGone()
        setState(LinkState.CONNECTED, "연결됨")
        CarHub.log("🔗 ${car?.name} 연결")
        // 앱의 🔊/🔇 설정을 다시 붙인다 (차·브로커를 다시 켜서 지난 값이 없어졌을 수 있다)
        car?.let { c -> link?.sendRetained(CarProtocol.speakerTopic(c.id), speakerJson(this, c.id)) }
    }

    override fun onDisconnected(reason: String) {
        // 잘 되다가 끊겼을 때만 기록에 남긴다 (다시 연결 시도마다 쌓이지 않게)
        if (CarHub.link.value.state == LinkState.CONNECTED) CarHub.log("⚠ ${car?.name} $reason")
        router.onCarGone() // 다시 붙어 status가 올 때까지 상태를 모른다 (#260)
        busyHold.drop() // 일하는 동안 쥔 것만 놓는다. 내내 깨워 두기(keepAwake) 중이면 그대로 둬 다시 붙기를 이어 간다
        carAtOwner = false // 끊긴 동안 차가 움직였을 수 있다 (#297)
        setState(LinkState.ERROR, reason)
    }

    override fun onCarOnline(online: Boolean) {
        val before = carOnline
        carOnline = online
        if (!online) carAtOwner = false // 차 프로그램이 꺼졌으면 남은 at_owner(retained)를 믿지 않는다 (#297)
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

    override fun onCarAtOwner(atOwner: Boolean) {
        // 차가 꺼진 뒤 남은 값(retained)은 믿지 않는다. 다시 켜지면 차가 새로 붙인다 (#297)
        carAtOwner = atOwner && carOnline != false
        val now = CarHub.link.value
        if (now.state != LinkState.CONNECTED) return // 연결되면 그때 같이 알린다
        // 하던 연결 문구·로봇카 state는 그대로 두고 주인 앞 여부만 바꿔 워치에 알린다
        setState(now.state, now.message, carState = now.carState)
    }

    override fun onLoginRejected(hadLogin: Boolean) {
        // 아이디·비밀번호는 기록·로그에 남기지 않는다. 화면이 팝업을 띄운다 (#189)
        val prompt = if (hadLogin) LoginPrompt.WRONG else LoginPrompt.REQUIRED
        val message = if (hadLogin) LOGIN_WRONG else LOGIN_REQUIRED
        CarHub.log("🔒 ${car?.name} $message")
        setState(LinkState.ERROR, message, loginPrompt = prompt)
    }

    override fun onCarMoved(car: CarInfo) {
        // 공유기를 다시 켜 차 IP가 바뀌었다: 다음에 서비스가 다시 살아나도 새 주소로 붙게 기억을 바꾼다 (#260)
        this.car = car
        container.lastCarStore.save(car)
        CarHub.log("🔎 ${car.name} 주소가 바뀌어 새 주소로 다시 붙어요")
    }

    override fun onSendFailed(reason: String) {
        CarHub.log("⚠ 로봇카로 보내지 못했어요 ($reason)")
    }

    override fun onStatus(json: String) {
        val status = CarProtocol.parseStatus(json) ?: return
        // 로봇카가 하는 일을 아래 기록에도 남긴다 (#142). 조이스틱 조종 중의 움직임·멈춤 답은 빼고 (#281)
        CarHub.logCarStatus(status.message, status.state)
        CarHub.carStatus.tryEmit(status) // 조종 중 "장애물 때문에 못 가요" (#205)
        PhoneBeacon.shared.onCarState(status.state) // 로봇카가 도착하면 폰 빛 신호도 끈다 (#148)
        busyHold.onCarState(status.state) // 일하는 동안만 폰을 깨워 둔다 (#260)
        busyGate.onCarState(status.state, status.id) // 일하는 중 새 명령 막기 (2026-12-15), 물어와 끝 (#325)
        // 기다리던 "보러 오기"가 있고 로봇카가 한가해졌으면 지금 보낸다 (#141)
        router.onCarState(status.state) { send(CarProtocol::fallTopic, it) }?.let(CarHub::log)
        // 낙상 확인 중이라 거절된 집 가기를 확인이 끝나면 다시 보낸다 (#275)
        container.goHomeAfterCheck.onCarState(status.state)?.let(CarHub::log)
        if (carOnline == false) return // "차 프로그램 꺼짐" 경고를 덮어쓰지 않는다
        // 워치에도 로봇카 state를 넘긴다 → 로봇카가 도착하면 워치 빛 신호가 꺼진다 (#105)
        setState(LinkState.CONNECTED, status.message.ifEmpty { status.state }, carState = status.state)
    }

    override fun onFallResult(json: String) {
        val result = CarProtocol.parseFallResult(json) ?: return
        container.goHomeAfterCheck.onCheckDone()?.let(CarHub::log) // 확인이 끝났다 (#275)
        val app = applicationContext
        // 서비스 범위가 아니라 앱 범위에서 돌린다 (#257): 문자를 보내는 도중 서비스가 꺼져도 취소되지 않게
        replyScope.launch {
            // 보호자 알림·문자는 폰이 보낸다 (로봇카는 확인 결과와 사진만 보낸다). 문구는 FallRouter가 정한다 (#216)
            val route = router.onResult(result)
            CarHub.log(route.log)
            container.fallAlarm.onUpdate(route) // 🆘 낙상 화면 글도 결과로 바꾼다 (#275)
            // 확정 + 알림 저장이면 차가 출동 영상을 올릴 토큰을 넘긴다 (#200). 실패해도 알림 흐름은 그대로
            route.outcome?.let { o -> launch { container.carVideoAuth.onFallOutcome(o, result.ts) { send(CarProtocol::videoAuthTopic, it) } } }
            route.alert?.let { FallNotifier.show(app, it) }
            // 사진은 워치로 보내지 않는다
            route.watchReply?.let { WatchBridge.send(app, WatchLink.MSG_FALL_RESULT, it) }
        }
    }

    // ── 로봇카로 보내기 ──

    /**
     * 워치·채팅에서 온 메시지를 로봇카로 보낸다. 연결돼 있지 않으면 false.
     * 화면 상태만 보지 않고 MQTT 연결도 확인한다 → 조용히 버리면서 "보냈어요"라고 하지 않는다 (#126)
     *
     * **멈춤은 예외 (#260).** "로봇카 응답 없음"·"프로그램 꺼짐"이어도 MQTT가 실제로 붙어 있으면 `stop`은 보내 본다
     * (응답 없음은 15초 동안 못 들었다는 뜻이지 꼭 끊겼다는 뜻이 아니다). 닿았는지 모르므로 결과는 그대로 false로 알린다.
     */
    private fun send(topicOf: (String) -> String, json: String): Boolean {
        val c = car ?: return false
        val topic = topicOf(c.id)
        if (CarHub.link.value.state != LinkState.CONNECTED) {
            if (topic == CarProtocol.cmdTopic(c.id) && CarLink.isStop(json) && link?.send(topic, json) == true) {
                CarHub.log("✋ 로봇카 응답이 없어도 멈춤은 보내 봤어요")
            }
            return false
        }
        val sent = link?.send(topic, json) ?: false
        // 명령을 보낸 직후 차의 "moving"이 오기 전까지도 깨워 둔다 (#260). 멈춤은 차가 곧 서니 쥐지 않는다
        if (sent && !CarLink.isStop(json)) busyHold.onCommandSent()
        return sent
    }

    // ── "보러 오기" 기다리기 (#141) ──

    /** 로봇카가 바빠 [FallRouter]가 "보러 오기"를 들고 있다 → 2분 뒤에도 남아 있으면 버렸다고 남긴다 */
    private fun expireCheckInLater() {
        scope.launch {
            delay(router.checkInWaitMs + 500)
            router.expireCheckIn()?.let(CarHub::log)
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
        // 주인 앞(#297)은 연결돼 있을 때만 믿는다: 끊긴 동안은 빛을 켜는 쪽이 안전하다
        val after = CarLinkState(state, car, message, carState, loginPrompt, carAtOwner = carAtOwner && state == LinkState.CONNECTED)
        if (carState == null) busyGate.reset() // 연결·끊김: 지난 로봇카 상태를 잊는다
        val before = CarHub.link.getAndUpdate { after }
        // 로봇카가 주인 앞에 오면 폰 빛 신호도 끈다 (어떤 명령으로 켰든, #297)
        PhoneBeacon.shared.onCarAtOwner(after.carAtOwner)
        // 워치에는 정말 바뀌었을 때만 (#260): 다시 연결 시도마다 같은 "끊김"을 급하게 보내 폰·워치를 깨우지 않게
        if (after.changedForWatch(before)) WatchBridge.publishStatus(this, after)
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

    companion object {
        // ── 알림 채널·번호, Intent 키 ──
        private const val CH_ONGOING = "car"
        private const val NOTIFY_ONGOING = 1
        private const val TAG = "WatchOutCar"

        /** 보호자 마무리(#275)를 듣지 못했을 때 다시 듣기까지 */
        private const val CLOSE_WATCH_RETRY_MS = 30_000L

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

        // ── 밖에서 부르는 함수 (화면·워치 리스너·폰 명령) ──

        @Volatile
        private var instance: CarConnectionService? = null

        /** 워치에 결과를 돌려주기 (블루투스를 기다리므로 부른 스레드를 막지 않게) */
        private val replyScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        private fun containerOf(context: Context): AppContainer = (context.applicationContext as WatchOutApp).container

        fun connect(context: Context, car: CarInfo) {
            context.startForegroundService(carIntent(context, car))
        }

        /**
         * 기억해 둔 마지막 로봇카에 다시 붙는다 (#216: 부팅, 서비스 없이 온 워치 낙상, #260: 앱을 열 때 MainActivity.onStart).
         * 기억한 차가 없거나 안드로이드가 뒤에서 켜기를 막으면 false (앱을 열면 다시 된다).
         */
        fun resume(context: Context): Boolean {
            if (instance != null) return true
            if (containerOf(context).lastCarStore.get() == null) return false
            return try {
                context.startForegroundService(Intent(context, CarConnectionService::class.java))
                true
            } catch (e: Exception) {
                // 안드로이드 12+: 앱이 뒤에 있으면 포그라운드 서비스를 못 켤 수 있다 (ForegroundServiceStartNotAllowedException)
                Log.w(TAG, "로봇카 연결 서비스를 다시 켜지 못했어요: ${e.javaClass.simpleName}")
                false
            }
        }

        /** 이 로봇카에 연결하라는 요청 (화면의 연결·다시 시도가 같이 쓴다) */
        private fun carIntent(context: Context, car: CarInfo): Intent =
            Intent(context, CarConnectionService::class.java)
                .putExtra(EXTRA_ID, car.id).putExtra(EXTRA_NAME, car.name)
                .putExtra(EXTRA_HOST, car.host).putExtra(EXTRA_PORT, car.port)

        /** 사용자가 [연결 끊기]를 눌렀다: 마지막 차도 잊는다 (다시 살아나 붙지 않게, #216) */
        fun disconnect(context: Context) {
            containerOf(context).lastCarStore.clear()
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
            val sent = service.link?.sendFast(CarProtocol.cmdTopic(c.id), json) ?: false
            if (sent) releasesEstop(json) // 조이스틱도 사람이 새로 시킨 것: 차가 강제 정지를 푼다 (#301)
            return sent
        }

        /** 사람이 새로 시킨 명령을 보냈으면 강제 정지가 풀렸다고 본다 (#301, [EstopLatch]) */
        private fun releasesEstop(json: String) {
            if (CarHub.estopped.value && EstopLatch.releasedBy(json)) CarHub.estopped.value = false
        }

        /**
         * 앱 🔊/🔇: 로봇카 소리 안내를 켜고 끄고 크기를 바꾼다 (#254, 설정은 차마다 저장, 연결될 때마다 다시 붙임).
         * 보냈으면 true
         */
        fun setSpeaker(context: Context, on: Boolean, volume: Int): Boolean {
            val service = instance ?: return false
            val c = service.car ?: return false
            SpeakerPrefs.set(context, c.id, on)
            SpeakerPrefs.setVolume(context, c.id, volume)
            if (CarHub.link.value.state != LinkState.CONNECTED) return false
            return service.link?.sendRetained(CarProtocol.speakerTopic(c.id), speakerJson(context, c.id)) ?: false
        }

        /** 저장한 켜기·끄기 + 크기로 만든 speaker 메시지 */
        private fun speakerJson(context: Context, carId: String): String =
            CarProtocol.speaker(SpeakerPrefs.isOn(context, carId), SpeakerPrefs.volume(context, carId))

        /**
         * 🛑 강제 정지: 명령 줄을 건너뛰어 바로 보내고(stop이라 [CarLink.send]가 급한 길로 보낸다),
         * 팔에도 직접 멈춤을 보낸다. 로봇카로 보냈으면 true.
         */
        fun forwardEmergencyStop(json: String): Boolean {
            val service = instance ?: return false
            val c = service.car ?: return false
            val sent = service.link?.send(CarProtocol.cmdTopic(c.id), json) ?: false
            service.link?.send(CarProtocol.armCmdTopic(c.id), CarProtocol.ARM_STOP)
            if (sent) {
                service.busyGate.onSent(json) // 물어와 중이었으면 끝난 것으로 (#300)
                CarHub.estopped.value = true // 🛑 강제 정지 중 띠 (#301)
            }
            return sent
        }

        /** 워치가 보낸 명령을 로봇카로 */
        private const val GO_HOME_CMD = "go_home"

        fun forwardCommand(command: String): ForwardResult {
            val service = instance ?: return ForwardResult.NOT_CONNECTED
            // 🆘 낙상 화면이 떠 있으면 멈춤 말고는 보내지 않는다: 상황 종료·직접 신고로만 끝낸다 (2026-12-15 사용자 결정)
            if (service.container.fallAlarm.blocks(command)) return ForwardResult.FALL_ALARM
            // 로봇카가 일하는 중·물어와 중·방금 같은 명령이면 멈춤·조이스틱·팔 접고 집으로 말고는 보내지 않는다 (2026-12-15, #300).
            // 기록은 부른 쪽이 [ForwardResult.note]로 남긴다 (누가 보낸 명령인지와 한 줄로)
            when (service.busyGate.check(command)) {
                BusyBlock.CAR_BUSY -> return ForwardResult.CAR_BUSY
                BusyBlock.FETCH -> return ForwardResult.FETCH_BUSY
                BusyBlock.REPEAT -> return ForwardResult.REPEAT
                null -> Unit
            }
            // 물어와면 id를 붙여 끝(같은 id의 답)을 알아본다 (#325)
            val json = service.busyGate.tagFetch(command)
            val sent = service.send(CarProtocol::cmdTopic, json)
            if (sent) {
                service.busyGate.onSent(json)
                releasesEstop(json)
            }
            // 사람이 다른 일을 시켰으면 "확인 끝나면 집으로"를 잊는다 (#275)
            if (sent && runCatching { Json.parseFlat(json)["cmd"] }.getOrNull() != GO_HOME_CMD) service.container.goHomeAfterCheck.cancel()
            return if (sent) ForwardResult.SENT else ForwardResult.NOT_CONNECTED
        }

        /**
         * 워치(또는 폰 시험 버튼)가 보낸 낙상 의심을 로봇카로 (#216: [FallRouter]가 정하고 여기서 실행한다).
         * - "보러 오기"(source "check", #45·#141)는 로봇카가 한가할 때만 보낸다. 바쁘면 2분까지 기다렸다가 보낸다. 폰 알림 없음.
         * - 진짜 낙상 의심은 보낸 **결과에 따라** 폰에 알린다. 못 보냈으면 "로봇카에 연결되지 않아 확인하러 못 가요"를 띄우고,
         *   워치가 보낸 것이면 워치에도 `delivered:false` 결과를 돌려준다.
         * - 서비스가 꺼져 있으면(안드로이드가 죽였거나 아직 안 켬) 마지막 차로 다시 켜 보고, 이번 것은 못 보낸 것으로 알린다.
         *
         * @param fromWatch 워치가 보낸 것인가 (폰 시험 버튼이면 false: 워치에 결과를 돌려주지 않는다)
         */
        fun forwardFall(context: Context, json: String, fromWatch: Boolean): ForwardResult {
            val app = context.applicationContext
            val service = instance
            if (service == null) resume(app) // 다음 것부터는 받게. 지금 것은 아래에서 "못 보냈어요"로 알린다
            val route = containerOf(app).fallRouter.forward(json, fromWatch) { j ->
                service?.send(CarProtocol::fallTopic, j) ?: false
            }
            CarHub.log(route.log)
            // 🆘 진짜 낙상 의심이면 앱 화면 대신 빨간 낙상 화면을 띄운다 (#275). 알림을 누르거나 앱을 열면 보인다
            containerOf(app).fallAlarm.onForwarded(json, route)
            route.alert?.let { FallNotifier.show(app, it, urgent = true) }
            route.watchReply?.let { reply -> replyScope.launch { WatchBridge.send(app, WatchLink.MSG_FALL_RESULT, reply) } }
            // 로봇카가 확인하러 못 가는 진짜 낙상 의심 → 보호자에게도 알린다 (#224). 끝나면 폰 알림을 결과로 바꾼다
            route.unchecked?.let { suspected ->
                replyScope.launch {
                    val done = containerOf(app).fallRouter.notifyUnchecked(suspected)
                    CarHub.log(done.log)
                    containerOf(app).fallAlarm.onUpdate(done)
                    done.alert?.let { FallNotifier.show(app, it) }
                }
            }
            if (route.result == ForwardResult.BUSY) service?.expireCheckInLater()
            return route.result
        }
    }
}

/** 워치 명령을 로봇카로 보낸 결과 */
enum class ForwardResult {
    SENT,
    NOT_CONNECTED,

    /** "보러 오기"인데 로봇카가 하던 일이 있어서 아직 보내지 않았다 (2분까지 기다렸다가 한가해지면 보낸다) */
    BUSY,

    /** 🆘 낙상 화면이 떠 있어 멈춤 말고는 보내지 않았다 ([com.watchout.mobile.emergency.FallAlarm.blocks]) */
    FALL_ALARM,

    /** 로봇카가 일하는 중이라 보내지 않았다 ([CarBusyGate]) */
    CAR_BUSY,

    /** 🐶 물어와 중이라 보내지 않았다 ([BusyBlock.FETCH], #300) */
    FETCH_BUSY,

    /** 같은 명령을 방금 보내서 또 보내지 않았다 ([BusyBlock.REPEAT], #300) */
    REPEAT,
    ;

    /**
     * 기록 줄 뒤에 붙일 까닭 (보냈으면 빈 글). 폰 버튼·워치·채팅이 같은 말을 쓴다 (#300:
     * 전에는 폰 버튼이 막혀도 "로봇카 연결 안 됨"으로 남았다).
     */
    val note: String
        get() = when (this) {
            SENT -> ""
            NOT_CONNECTED -> " (로봇카 연결 안 됨)"
            BUSY -> " (로봇카가 하던 일이 있어 보러 가지 않음)"
            CAR_BUSY -> " (⏳ 로봇카가 하던 일이 있어 보내지 않음 · 멈춤만 받아요)"
            FETCH_BUSY -> " (⏳ 🐶 물어와 중이라 보내지 않음 · 끝났는데도 막히면 ✋ 멈춰)"
            REPEAT -> " (방금 같은 명령을 보내서 한 번만 보냄)"
            FALL_ALARM -> " (낙상 화면 중이라 보내지 않음: 상황 종료·직접 신고로 끝내 주세요)"
        }

    /**
     * 폰이 일부러 막았을 때 워치에 보여 줄 까닭 ([WatchLink.cmdBlocked], #300). 보냈거나 연결 문제면 null.
     * 워치는 이 명령으로 켜거나 끈 빛 신호를 되돌린다.
     */
    val watchWhy: String?
        get() = when (this) {
            CAR_BUSY -> "로봇카가 하던 일이 있어 안 보냈어요"
            FETCH_BUSY -> "물어와 중이라 안 보냈어요"
            REPEAT -> "방금 같은 명령을 보냈어요"
            FALL_ALARM -> "낙상 화면 중이라 안 보냈어요"
            SENT, NOT_CONNECTED, BUSY -> null
        }
}
