// 로봇카와의 MQTT 연결 하나 (Paho, QoS 1, 확인 편지만 QoS 0) (#34·#126).
// 연결·다시 연결·보내기·받기를 전용 스레드 하나에서 하고, LinkWatchdog로 정말 살아 있는지 5초마다 확인한다.
// 멈춤(stop)만은 그 줄에 서지 않고 따로 있는 급한 줄로 바로 나간다 (#216).
package com.watchout.mobile.car

import android.os.SystemClock
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json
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
 * - 끊기면 Paho가 스스로 다시 연결한다. 다시 붙으면 구독도 다시 한다.
 * - **Paho만 믿지 않는다 (#126).** 5초마다 자기한테 확인 편지(ping)를 보내고, [LinkWatchdog]가
 *   15초 넘게 아무것도 못 들었다고 하면 "응답 없음"을 알리고 연결을 통째로 새로 만든다.
 *   처음 연결이 실패했을 때도 5초마다 다시 시도한다 (Paho 자동 재연결은 한 번 붙은 뒤에만 돈다).
 * - 네트워크 작업은 전용 스레드 하나에서 한다. 화면 스레드를 막지 않는다.
 * - **멈춤이 먼저 (#216).** QoS 1 보내기는 브로커의 답(PUBACK)을 최대 [waitMs] 기다리며 그 스레드를 잡고 있다.
 *   그래서 `stop` 명령은 그 줄에 서지 않고 급한 줄([urgent])에서 바로 Paho에 넘긴다.
 *   멈춤보다 먼저 줄 서 있었지만 아직 나가지 않은 명령(cmd 토픽)은 버린다 — 멈춘 뒤에 "이리 와"가 늦게 나가면 위험하다.
 *   낙상 의심(fall 토픽) 등 다른 토픽은 버리지 않는다.
 *
 * 메시지는 QoS 1(최소 한 번 전달)로 보낸다. "멈춰" 같은 명령이 빠지면 안 되기 때문이다.
 * 확인 편지만 QoS 0이다 (지난 편지는 쓸모없다).
 *
 * 차에 비밀번호가 걸려 있으면 [login]으로 접속한다 (#189, 차 쪽 #135). 없으면(null) 비밀번호 없이 접속한다.
 * 브로커가 아이디·비밀번호 때문에 거절하면 5초마다 다시 시도하지 않고 멈춘 뒤 [Listener.onLoginRejected]로 알린다
 * (틀린 비밀번호로 계속 두드려 봐야 소용없다). 새 아이디·비밀번호로 연결을 새로 만들면 다시 시도한다.
 */
class CarLink(
    private val car: CarInfo,
    private val listener: Listener,
    /** 차 MQTT 아이디·비밀번호 (#189). 차에 비밀번호가 없으면 null */
    private val login: CarLogin? = null,
    /** 잠든 시간까지 세는 시계. 폰이 깨어나자마자 "오래 못 들었다"를 알 수 있다 */
    private val clock: () -> Long = SystemClock::elapsedRealtime,
    /** 보내기·구독·접속이 답을 기다리는 최대 시간. 시험은 짧게 바꾼다 */
    private val waitMs: Long = WAIT_MS,
) {

    interface Listener {
        fun onConnected()
        fun onDisconnected(reason: String)

        /** 차 프로그램이 살아 있는지 (`online` 토픽, #126) */
        fun onCarOnline(online: Boolean)
        fun onStatus(json: String)
        fun onFallResult(json: String)

        /** 보내려던 메시지가 브로커에 닿았는지 확인하지 못했다 */
        fun onSendFailed(reason: String)

        /**
         * 차가 아이디·비밀번호 때문에 접속을 거절했다 (#189). 다시 시도하지 않고 멈춘 상태다.
         * @param hadLogin 아이디·비밀번호를 넣어 접속했나 (true면 틀린 것, false면 차가 비밀번호를 요구함)
         */
        fun onLoginRejected(hadLogin: Boolean)
    }

    // ── 상태 ──

    private val io = Executors.newSingleThreadScheduledExecutor { Thread(it, "car-link") }

    /** 멈춤 전용 줄 (#216). [io]가 앞 메시지의 답을 기다리느라 막혀 있어도 멈춤은 바로 나간다 */
    private val urgent = Executors.newSingleThreadExecutor { Thread(it, "car-link-stop") }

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

    /** "응답 없음"을 이미 알렸나 (다시 붙을 때까지 같은 말을 5초마다 되풀이하지 않게) */
    @Volatile
    private var reportedNoReply = false

    /** 차가 아이디·비밀번호로 거절했다 → 다시 시도하지 않는다 (#189) */
    @Volatile
    private var loginRejected = false

    // ── 연결·감시 ──

    fun connect() {
        io.execute(::open)
        io.scheduleWithFixedDelay(::tick, LinkWatchdog.PING_EVERY_MS, LinkWatchdog.PING_EVERY_MS, TimeUnit.MILLISECONDS)
    }

    /** 5초마다 (통신 스레드): 연결 상태를 확인하고 확인 편지를 보낸다 */
    private fun tick() {
        if (closed || loginRejected) return
        val c = client ?: return open() // 처음 연결이 실패했다 → 다시 시도
        when (watchdog.check(clock())) {
            LinkWatchdog.Verdict.NOT_CONNECTED -> Unit // Paho가 다시 연결하는 중
            LinkWatchdog.Verdict.NO_REPLY -> {
                if (!reportedNoReply) {
                    reportedNoReply = true
                    tell { onDisconnected(NO_REPLY) }
                }
                reopen(c)
            }
            LinkWatchdog.Verdict.OK, LinkWatchdog.Verdict.CAR_OFFLINE -> {
                val topic = pingTopic ?: return
                val ping = CarProtocol.ping(System.currentTimeMillis(), LinkWatchdog.PING_EVERY_MS).toByteArray(Charsets.UTF_8)
                runCatching { c.publish(topic, ping, QOS_PING, false) }
            }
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
                try {
                    c.subscribe(
                        arrayOf(
                            CarProtocol.statusTopic(car.id),
                            CarProtocol.fallResultTopic(car.id),
                            CarProtocol.onlineTopic(car.id),
                            ping,
                        ),
                        intArrayOf(QOS, QOS, QOS, QOS_PING),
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
                    isAutomaticReconnect = true
                    maxReconnectDelay = MAX_RECONNECT_DELAY_MS // 기본 128초는 응급용으로 너무 길다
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
            discard(c)
            if (e is MqttException && CarLogin.isAuthFailure(e.reasonCode)) {
                loginRejected = true
                tell { onLoginRejected(hadLogin = login != null) }
            } else {
                tell { onDisconnected("연결 실패: ${e.message ?: e.javaClass.simpleName}") }
            }
        }
    }

    /** 응답 없는 연결을 버리고 새로 만든다 (통신 스레드에서만) */
    private fun reopen(old: MqttClient) {
        client = null
        pingTopic = null
        watchdog.onDisconnected()
        discard(old)
        open()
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

    /** 로봇카 멈춤 명령인가 (`{"cmd":"stop",...}`) */
    private fun isStop(json: String): Boolean =
        runCatching { Json.parseFlat(json)["cmd"] == CarCommand.STOP.wireCmd }.getOrDefault(false)

    fun close() {
        closed = true
        io.execute {
            val c = client ?: return@execute
            client = null
            runCatching { c.disconnect(1000) } // 정상 인사 (브로커에 "나가요")
            discard(c)
        }
        io.shutdown() // 5초 확인 타이머도 함께 멈춘다
        urgent.shutdown()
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
        private const val MAX_RECONNECT_DELAY_MS = 10_000
    }
}
