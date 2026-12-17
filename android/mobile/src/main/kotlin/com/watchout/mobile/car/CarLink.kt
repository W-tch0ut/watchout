// 로봇카와의 MQTT 연결 하나 (Paho, QoS 1, 확인 편지만 QoS 0) (#34·#126).
// 연결·다시 연결·보내기·받기를 전용 스레드 하나에서 하고, LinkWatchdog로 정말 살아 있는지 1초마다 확인한다.
// 멈춤(stop)만은 그 줄에 서지 않고 따로 있는 급한 줄로 바로 나간다 (#216).
// 끊기면 Paho에 맡기지 않고 직접 다시 붙는다: 점점 길게 기다리고, 오래 안 붙으면 같은 차를 방송으로 다시 찾는다 (#260).
package com.watchout.mobile.car

import android.os.SystemClock
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json
import kotlinx.coroutines.runBlocking
import org.eclipse.paho.client.mqttv3.IMqttDeliveryToken
import org.eclipse.paho.client.mqttv3.MqttCallbackExtended
import org.eclipse.paho.client.mqttv3.MqttClient
import org.eclipse.paho.client.mqttv3.MqttConnectOptions
import org.eclipse.paho.client.mqttv3.MqttException
import org.eclipse.paho.client.mqttv3.MqttMessage
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * 로봇카와의 MQTT 연결.
 *
 * - 명령·낙상 의심을 보내고([send]), 차의 상태·낙상 확인 결과·살아 있음(online)을 받는다([Listener]).
 * - **Paho만 믿지 않는다 (#126).** 1초마다 자기한테 확인 편지(ping)를 보내고([LinkWatchdog.PING_EVERY_MS]),
 *   [LinkWatchdog]가 15초 넘게 아무것도 못 들었다고 하면 "응답 없음"을 알리고 연결을 통째로 새로 만든다.
 * - **다시 붙기는 우리가 한다 (#260).** Paho 자동 재연결은 끈다: 옛 주소만 끝없이 두드리고, 비밀번호 거절(MQTT 4·5)도
 *   조용히 되풀이해서 팝업이 뜨지 않았다. 끊기거나 접속이 실패하면 연결을 버리고 [retryDelayMs]만큼 기다렸다가
 *   (1·2·4·8·16초, 그 뒤 20초마다) 처음 연결과 똑같은 길([open])로 다시 붙는다 → 비밀번호 거절은 늘 [Listener.onLoginRejected].
 * - **주소가 바뀌면 다시 찾는다 (#260).** 공유기를 다시 켜 차 IP가 바뀌면 옛 주소로는 영영 안 붙는다.
 *   [Timing.rediscoverAfterMs] 넘게 못 붙으면 [finder]로 같은 id의 차를 방송(UDP 47474)에서 다시 찾고,
 *   주소가 다르면 새 주소로 붙고 [Listener.onCarMoved]로 알린다 (찾기는 [Timing.rediscoverEveryMs]에 한 번까지).
 * - 네트워크 작업은 전용 스레드 하나에서 한다. 화면 스레드를 막지 않는다.
 * - **확인 편지는 따로 보낸다 (#298).** 편지가 명령과 같은 줄([io])에 서면, 명령이 답(PUBACK)을 최대 [waitMs] 기다리는 동안
 *   편지도 못 나가 차가 "폰과 끊김"으로 멈췄다 (2026-12-16 실물: 1초 간격인데 1~5초씩 끊김). 그래서 편지는 편지 전용 줄([pinger])에서
 *   1초마다 보낸다. QoS 0이라 답을 기다리지 않는다. 다시 붙기·연결 버리기는 그대로 [io]가 한다.
 * - **멈춤이 먼저 (#216).** QoS 1 보내기는 브로커의 답(PUBACK)을 최대 [waitMs] 기다리며 그 스레드를 잡고 있다.
 *   그래서 `stop` 명령은 그 줄에 서지 않고 급한 줄([urgent])에서 바로 Paho에 넘긴다.
 *   멈춤보다 먼저 줄 서 있었지만 아직 나가지 않은 명령(cmd 토픽)은 버린다 — 멈춘 뒤에 "이리 와"가 늦게 나가면 위험하다.
 *   낙상 의심(fall 토픽) 등 다른 토픽은 버리지 않는다.
 *
 * 메시지는 QoS 1(최소 한 번 전달)로 보낸다. "멈춰" 같은 명령이 빠지면 안 되기 때문이다.
 * 확인 편지만 QoS 0이다 (지난 편지는 쓸모없다).
 *
 * 차에 비밀번호가 걸려 있으면 [login]으로 접속한다 (#189, 차 쪽 #135). 없으면(null) 비밀번호 없이 접속한다.
 * 브로커가 아이디·비밀번호 때문에 거절하면(처음이든 다시 붙을 때든) 다시 시도하지 않고 멈춘 뒤 [Listener.onLoginRejected]로 알린다
 * (틀린 비밀번호로 계속 두드려 봐야 소용없다). 새 아이디·비밀번호로 연결을 새로 만들면 다시 시도한다.
 */
class CarLink(
    car: CarInfo,
    private val listener: Listener,
    /** 차 MQTT 아이디·비밀번호 (#189). 차에 비밀번호가 없으면 null */
    private val login: CarLogin? = null,
    /** 잠든 시간까지 세는 시계. 폰이 깨어나자마자 "오래 못 들었다"를 알 수 있다 */
    private val clock: () -> Long = SystemClock::elapsedRealtime,
    /** 보내기·구독·접속이 답을 기다리는 최대 시간. 시험은 짧게 바꾼다 */
    private val waitMs: Long = WAIT_MS,
    /** 오래 못 붙으면 같은 차를 다시 찾는 길 (#260). null이면 다시 찾지 않는다 (시험) */
    private val finder: CarFinder? = null,
    /** 다시 붙기·다시 찾기 시간. 시험은 짧게 바꾼다 */
    private val timing: Timing = Timing(),
) {

    /** 다시 붙기·다시 찾기 시간 (#260). 시각은 [clock]과 같은 ms */
    data class Timing(
        /** 첫 다시 붙기 전 기다림. 실패할 때마다 두 배 */
        val retryMinMs: Long = 1_000L,
        /** 다시 붙기 간격의 최대. 차가 꺼진 밤에 폰·워치를 자꾸 깨우지 않게 (#260) */
        val retryMaxMs: Long = 20_000L,
        /** 이만큼 못 붙으면 방송으로 같은 차를 다시 찾는다 */
        val rediscoverAfterMs: Long = 15_000L,
        /** 다시 찾기 사이 최소 간격 (찾기 한 번에 약 4초 동안 Wi-Fi 방송을 듣는다) */
        val rediscoverEveryMs: Long = 60_000L,
    )

    interface Listener {
        fun onConnected()
        fun onDisconnected(reason: String)

        /** 차 프로그램이 살아 있는지 (`online` 토픽, #126) */
        fun onCarOnline(online: Boolean)

        /** 로봇카가 주인 앞인지 (`at_owner` 토픽, retained, #297). 가져와·물어와 빛 신호를 켤지 정한다 */
        fun onCarAtOwner(atOwner: Boolean) = Unit
        fun onStatus(json: String)
        fun onFallResult(json: String)

        /** 보내려던 메시지가 브로커에 닿았는지 확인하지 못했다 */
        fun onSendFailed(reason: String)

        /**
         * 차가 아이디·비밀번호 때문에 접속을 거절했다 (#189). 다시 시도하지 않고 멈춘 상태다.
         * @param hadLogin 아이디·비밀번호를 넣어 접속했나 (true면 틀린 것, false면 차가 비밀번호를 요구함)
         */
        fun onLoginRejected(hadLogin: Boolean)

        /**
         * 같은 차(id)를 방송에서 다시 찾았는데 주소가 바뀌었다 (#260). 이제 [car] 주소로 붙는다.
         * 부르는 쪽은 마지막 차 기억을 새 주소로 바꾼다
         */
        fun onCarMoved(car: CarInfo) = Unit
    }

    // ── 상태 ──

    /** 지금 붙는 차. id는 그대로이고 주소(host·port)만 다시 찾기로 바뀔 수 있다 (#260) */
    @Volatile
    private var car: CarInfo = car

    private val io = Executors.newSingleThreadScheduledExecutor { Thread(it, "car-link") }

    /** 멈춤 전용 줄 (#216). [io]가 앞 메시지의 답을 기다리느라 막혀 있어도 멈춤은 바로 나간다 */
    private val urgent = Executors.newSingleThreadExecutor { Thread(it, "car-link-stop") }

    /** 확인 편지 전용 줄 (#298). [io]가 앞 메시지의 답을 기다리느라 막혀 있어도 편지는 1초마다 나간다 */
    private val pinger = Executors.newSingleThreadScheduledExecutor { Thread(it, "car-link-ping") }

    /**
     * 멈춤을 보낼 때마다 1씩 는다. cmd 토픽 메시지는 줄 설 때 이 값을 기억했다가, 차례가 왔을 때 값이 바뀌었으면
     * (그사이 멈춤이 먼저 나갔으면) 보내지 않는다.
     */
    private val stopGeneration = AtomicLong()
    private val watchdog = LinkWatchdog()

    /**
     * 지금 쓰는(또는 접속 중인) 연결. 버린 연결의 콜백은 이것과 비교해 무시한다 —
     * 접속이 시간 초과로 실패한 연결이 나중에 몰래 붙어서 상태를 바꾸는 "유령 연결"을 막는다.
     */
    @Volatile
    private var client: MqttClient? = null

    /** 지금 쓰는 연결의 확인 편지 토픽 (연결마다 client id가 달라서 바뀐다) */
    @Volatile
    private var pingTopic: String? = null

    /** [close] 뒤에는 아무것도 하지 않고, 화면에도 알리지 않는다 (새 연결의 상태를 덮어쓰지 않게) */
    @Volatile
    private var closed = false

    /** "응답 없음"을 이미 알렸나 (다시 붙을 때까지 같은 말을 다시 시도마다 되풀이하지 않게) */
    @Volatile
    private var reportedNoReply = false

    /** 차가 아이디·비밀번호로 거절했다 → 다시 시도하지 않는다 (#189) */
    @Volatile
    private var loginRejected = false

    /** 마지막으로 붙은 뒤 연달아 실패한 다시 붙기 수 ([retryDelayMs]). 붙으면 0 */
    @Volatile
    private var failures = 0

    /** 다음 다시 붙기를 해도 되는 시각 ([clock]) */
    @Volatile
    private var nextTryAt = 0L

    /** 못 붙은 채로 있기 시작한 시각. 붙어 있으면 null (#260 다시 찾기) */
    @Volatile
    private var downSince: Long? = null

    /** 다음 다시 찾기를 해도 되는 시각 */
    @Volatile
    private var nextFindAt = 0L

    // ── 연결·감시 ──

    fun connect() {
        downSince = clock()
        io.execute(::open)
        io.scheduleWithFixedDelay(::tick, LinkWatchdog.PING_EVERY_MS, LinkWatchdog.PING_EVERY_MS, TimeUnit.MILLISECONDS)
        pinger.scheduleWithFixedDelay(::sendPing, LinkWatchdog.PING_EVERY_MS, LinkWatchdog.PING_EVERY_MS, TimeUnit.MILLISECONDS)
    }

    /**
     * 1초마다 (편지 전용 줄, #298): 붙어 있고 감시견이 괜찮다고 하면 확인 편지를 보낸다.
     * 편지에는 간격 `every_ms`를 꼭 넣는다. 없으면 차가 예전 앱(5초 간격)으로 보고 12초를 기다린다.
     */
    private fun sendPing() {
        if (closed || loginRejected) return
        val c = client ?: return
        val topic = pingTopic ?: return
        if (!c.isConnected) return
        when (watchdog.check(clock())) {
            LinkWatchdog.Verdict.OK, LinkWatchdog.Verdict.CAR_OFFLINE -> {
                val ping = CarProtocol.ping(System.currentTimeMillis(), LinkWatchdog.PING_EVERY_MS).toByteArray(Charsets.UTF_8)
                runCatching { c.publish(topic, ping, QOS_PING, false) }
            }
            // 접속 중이거나 응답 없음: 연결 다시 만들기는 [tick]이 한다
            LinkWatchdog.Verdict.NOT_CONNECTED, LinkWatchdog.Verdict.NO_REPLY -> Unit
        }
    }

    /** 1초마다 (통신 스레드): 연결 상태를 확인한다. 끊겨 있으면 때가 됐을 때 다시 붙는다. 편지는 [sendPing]이 보낸다 */
    private fun tick() {
        if (closed || loginRejected) return
        val now = clock()
        val c = client
        if (c == null) { // 접속 실패·끊김으로 버렸다 → 기다릴 만큼 기다렸으면 다시 붙는다 (#260)
            if (now >= nextTryAt) retry(now)
            return
        }
        when (watchdog.check(now)) {
            LinkWatchdog.Verdict.NOT_CONNECTED -> Unit // 접속·구독이 아직 안 끝났다
            LinkWatchdog.Verdict.NO_REPLY -> {
                if (!reportedNoReply) {
                    reportedNoReply = true
                    tell { onDisconnected(NO_REPLY) }
                }
                drop(c)
                retry(now)
            }
            LinkWatchdog.Verdict.OK, LinkWatchdog.Verdict.CAR_OFFLINE -> Unit // 편지는 [sendPing]이 보낸다 (#298)
        }
    }

    /** 새 MQTT 연결을 만든다 (통신 스레드에서만) */
    private fun open() {
        if (closed || loginRejected) return
        // 연결마다 새 이름: 브로커(특히 amqtt)가 이전 연결의 찌꺼기와 헷갈리지 않게
        val clientId = "phone-" + System.currentTimeMillis()
        val ping = CarProtocol.pingTopic(car.id, clientId)
        val c = MqttClient(car.brokerUri, clientId, MemoryPersistence())
        // 보내기·구독이 답을 영원히 기다리지 않게 한다. 기다리는 동안 통신 스레드가 막히면 감시도 멈춘다
        c.timeToWait = waitMs
        c.setCallback(object : MqttCallbackExtended {
            override fun connectComplete(reconnect: Boolean, serverURI: String?) {
                if (client !== c) return // 버린 연결
                watchdog.onConnected(clock())
                failures = 0
                nextTryAt = 0L
                downSince = null
                try {
                    c.subscribe(
                        arrayOf(
                            CarProtocol.statusTopic(car.id),
                            CarProtocol.fallResultTopic(car.id),
                            CarProtocol.onlineTopic(car.id),
                            CarProtocol.atOwnerTopic(car.id),
                            ping,
                        ),
                        intArrayOf(QOS, QOS, QOS, QOS, QOS_PING),
                    )
                } catch (e: Exception) {
                    // 구독이 안 되면 확인 편지도 안 돌아온다 → 15초 뒤 감시견이 연결을 새로 만든다
                    tell { onDisconnected("구독 실패: ${e.message ?: e.javaClass.simpleName}") }
                    return
                }
                reportedNoReply = false
                tell { onConnected() }
            }

            override fun connectionLost(cause: Throwable?) {
                if (client !== c) return
                watchdog.onDisconnected()
                // 이 연결은 버리고 다음 확인(1초 안)에 우리가 다시 붙는다 (#260: 주소 다시 찾기·비밀번호 거절을 같은 길로)
                runCatching { io.execute { if (client === c) drop(c) } } // 닫는 중이면 줄이 이미 닫혔다
                tell { onDisconnected(cause?.message ?: "연결 끊김") }
            }

            override fun messageArrived(topic: String, message: MqttMessage) {
                if (client !== c) return
                watchdog.onHeard(clock())
                val text = String(message.payload, Charsets.UTF_8)
                when (topic) {
                    CarProtocol.statusTopic(car.id) -> tell { onStatus(text) }
                    CarProtocol.fallResultTopic(car.id) -> tell { onFallResult(text) }
                    CarProtocol.onlineTopic(car.id) -> CarProtocol.parseOnline(text)?.let { online ->
                        watchdog.onCarOnline(online, clock())
                        tell { onCarOnline(online) }
                    }
                    CarProtocol.atOwnerTopic(car.id) -> CarProtocol.parseAtOwner(text)?.let { atOwner ->
                        tell { onCarAtOwner(atOwner) }
                    }
                    // 확인 편지(ping)는 onHeard로 충분하다
                }
            }

            override fun deliveryComplete(token: IMqttDeliveryToken?) = Unit
        })
        // 접속 전에 정해 둔다: 접속 중에 오는 connectComplete가 "지금 연결"인지 알아볼 수 있게
        client = c
        pingTopic = ping
        try {
            c.connect(
                MqttConnectOptions().apply {
                    // Paho 자동 재연결은 쓰지 않는다 (#260): 옛 주소만 두드리고 비밀번호 거절을 알려 주지 않는다. [retry]가 한다
                    isAutomaticReconnect = false
                    isCleanSession = true
                    connectionTimeout = CONNECT_TIMEOUT_S
                    keepAliveInterval = KEEP_ALIVE_S
                    login?.let {
                        userName = it.user
                        password = it.password.toCharArray()
                    }
                },
            )
        } catch (e: Exception) {
            client = null
            pingTopic = null
            if (downSince == null) downSince = clock()
            discard(c)
            if (e is MqttException && CarLogin.isAuthFailure(e.reasonCode)) {
                loginRejected = true
                tell { onLoginRejected(hadLogin = login != null) }
            } else {
                tell { onDisconnected("연결 실패: ${e.message ?: e.javaClass.simpleName}") }
            }
        }
    }

    /** 끊겼거나 응답 없는 연결을 버린다. 다음 [tick]이 [retry]로 다시 붙는다 (통신 스레드에서만) */
    private fun drop(old: MqttClient) {
        client = null
        pingTopic = null
        watchdog.onDisconnected()
        if (downSince == null) downSince = clock()
        discard(old)
    }

    /**
     * 다시 붙는다 (통신 스레드에서만, #260). 다음 시도 시각을 [retryDelayMs]만큼 뒤로 미루고,
     * 오래 못 붙었으면 먼저 같은 차를 다시 찾아 본다. 접속은 처음과 같은 [open]이라 비밀번호 거절도 똑같이 알린다.
     */
    private fun retry(now: Long) {
        failures++
        nextTryAt = now + retryDelayMs(failures, timing)
        rediscoverIfDue(now)
        open()
    }

    /** [Timing.rediscoverAfterMs] 넘게 못 붙었으면 방송에서 같은 id의 차를 찾아, 주소가 바뀌었으면 바꾼다 (#260) */
    private fun rediscoverIfDue(now: Long) {
        val f = finder ?: return
        val since = downSince ?: return
        if (now - since < timing.rediscoverAfterMs || now < nextFindAt) return
        nextFindAt = now + timing.rediscoverEveryMs
        // 찾기는 약 4초 걸린다. 이 스레드는 어차피 붙을 때까지 보낼 것이 없다 (멈춤은 연결이 있어야 나가고, 급한 줄은 따로다)
        val found = runCatching { runBlocking { f.scan() } }.getOrNull()?.firstOrNull { it.id == car.id } ?: return
        if (found.key == car.key || closed) return
        car = found
        tell { onCarMoved(found) }
    }

    /**
     * 연결을 확실히 버린다. 그냥 close()는 "아직 접속 중"이면 실패해서 연결이 살아남는다
     * (2026-12-02 폰 시험에서 연결이 두 번 붙은 원인). 끊기를 강제하고 close(force)로 닫는다.
     */
    private fun discard(c: MqttClient) {
        runCatching { c.disconnectForcibly(0, 1000) }
        runCatching { c.close(true) }
    }

    // ── 보내기·닫기 ──

    /**
     * 보내기를 줄 세운다. 지금 연결돼 있지 않으면 **false** (조용히 버리지 않는다, #126).
     * 보내다가 실패하면 [Listener.onSendFailed]로 알린다.
     * `stop` 명령은 줄을 건너뛰어 바로 보낸다 (#216, [urgent]).
     */
    fun send(topic: String, json: String): Boolean =
        if (isStop(json)) publishUrgent(topic, json) else publish(topic, json, QOS)

    /**
     * 조이스틱 조종(drive, #205)처럼 1초에 여러 번 보내는 메시지: QoS 0 (확인 편지와 같다).
     * 하나가 빠져도 0.15초 뒤 다음 것이 오고, 지난 속도를 늦게라도 다시 보내면 오히려 위험하다.
     * 손을 뗄 때의 stop은 [send](QoS 1)로 확실히 보낸다.
     */
    fun sendFast(topic: String, json: String): Boolean = publish(topic, json, QOS_PING)

    /** 설정처럼 브로커에 붙여 두는 메시지 (retained, QoS 1). 차가 나중에 켜져도 마지막 값을 받는다 */
    fun sendRetained(topic: String, json: String): Boolean {
        val c = client
        if (closed || c == null || !c.isConnected) return false
        io.execute {
            try {
                c.publish(topic, json.toByteArray(Charsets.UTF_8), QOS, true)
            } catch (e: Exception) {
                tell { onSendFailed(e.message ?: e.javaClass.simpleName) }
            }
        }
        return true
    }

    private fun publish(topic: String, json: String, qos: Int): Boolean {
        val c = client
        if (closed || c == null || !c.isConnected) return false
        // 명령은 줄 선 때의 멈춤 번호를 기억한다. 차례가 오기 전에 멈춤이 먼저 나갔으면 버린다
        val generation = stopGeneration.get()
        val isCommand = topic == CarProtocol.cmdTopic(car.id)
        io.execute {
            if (isCommand && generation != stopGeneration.get()) return@execute
            try {
                c.publish(topic, json.toByteArray(Charsets.UTF_8), qos, false)
            } catch (e: Exception) {
                tell { onSendFailed(e.message ?: e.javaClass.simpleName) }
            }
        }
        return true
    }

    /** 멈춤: [io] 줄을 건너뛰어 [urgent]에서 바로 보낸다. 앞에 줄 선 명령은 버리게 한다 */
    private fun publishUrgent(topic: String, json: String): Boolean {
        val c = client
        if (closed || c == null || !c.isConnected) return false
        stopGeneration.incrementAndGet()
        urgent.execute {
            try {
                c.publish(topic, json.toByteArray(Charsets.UTF_8), QOS, false)
            } catch (e: Exception) {
                tell { onSendFailed(e.message ?: e.javaClass.simpleName) }
            }
        }
        return true
    }


    fun close() {
        closed = true
        io.execute {
            val c = client ?: return@execute
            client = null
            runCatching { c.disconnect(1000) } // 정상 인사 (브로커에 "나가요")
            discard(c)
        }
        io.shutdown() // 1초 확인 타이머도 함께 멈춘다
        urgent.shutdown()
        pinger.shutdown() // 1초 편지도 멈춘다 (#298)
    }

    private inline fun tell(block: Listener.() -> Unit) {
        if (!closed) listener.block()
    }

    companion object {
        /** 15초 넘게 아무것도 못 들었을 때 화면·워치에 보이는 말 ([LinkWatchdog.Verdict.NO_REPLY]) */
        const val NO_REPLY = "로봇카 응답 없음 · 다시 연결하는 중"

        /** 명령·낙상 등 모든 메시지: 최소 한 번 전달 (#34) */
        private const val QOS = 1

        /** 확인 편지(ping): 지난 편지는 쓸모없다 (#126) */
        private const val QOS_PING = 0

        /** 접속 제한(초) */
        private const val CONNECT_TIMEOUT_S = 8

        /** Paho 자체 keep-alive(초). 폰이 잠들면 멈추므로 [LinkWatchdog]가 따로 본다 */
        private const val KEEP_ALIVE_S = 15

        /** 보내기·구독·접속이 답을 기다리는 최대 시간. 접속 제한([CONNECT_TIMEOUT_S] 8초)보다 길어야 한다 */
        private const val WAIT_MS = 10_000L

        /** 로봇카 멈춤 명령인가 (`{"cmd":"stop",...}`). 서비스도 "응답 없음" 중 멈춤을 보낼지 볼 때 쓴다 (#260) */
        fun isStop(json: String): Boolean =
            runCatching { Json.parseFlat(json)["cmd"] == CarCommand.STOP.wireCmd }.getOrDefault(false)

        /** [failures]번째 다시 붙기 뒤 기다릴 시간: 1·2·4·8·16초, 그 뒤 [Timing.retryMaxMs] (#260) */
        fun retryDelayMs(failures: Int, timing: Timing = Timing()): Long {
            val shift = (failures - 1).coerceIn(0, 20)
            return (timing.retryMinMs shl shift).coerceAtMost(timing.retryMaxMs)
        }
    }
}
