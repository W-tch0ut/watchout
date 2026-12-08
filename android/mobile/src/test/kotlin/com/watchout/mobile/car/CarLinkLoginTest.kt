// CarLink 아이디·비밀번호 접속 시험 (#189): 시험 안에 띄운 작은 MQTT 브로커에 진짜 Paho로 붙어 본다.
package com.watchout.mobile.car

import com.watchout.gesture.CarInfo
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * 차 브로커(mosquitto)에 비밀번호를 걸었을 때 폰이 어떻게 되는지 본다.
 * 실제 차는 비밀번호를 걸지 않아서(팀 결정) 이 시험이 그 기능을 확인하는 곳이다.
 *
 * [FakeBroker]는 MQTT 3.1.1에서 이 시험에 필요한 만큼만 한다: CONNECT를 읽고 아이디·비밀번호를 보고
 * CONNACK(0 성공, 4 틀림, 5 권한 없음)으로 답하고, 붙은 뒤 SUBSCRIBE에는 SUBACK, PINGREQ에는 PINGRESP로 답한다.
 */
class CarLinkLoginTest {

    private val brokers = mutableListOf<FakeBroker>()
    private val links = mutableListOf<CarLink>()

    @AfterEach
    fun tearDown() {
        links.forEach { it.close() }
        brokers.forEach { it.close() }
    }

    @Test
    fun `비밀번호가 없는 차에는 지금처럼 비밀번호 없이 붙는다`() {
        val broker = broker(login = null)
        val events = connect(broker, login = null)

        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))
        assertNull(events.rejected)
        assertEquals(listOf(Seen(null, null)), broker.seen)
    }

    @Test
    fun `맞는 아이디·비밀번호로 접속에 넣어 보내고 붙는다`() {
        val broker = broker(login = CarLogin("watchout", "s3cret"))
        val events = connect(broker, login = CarLogin("watchout", "s3cret"))

        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))
        assertNull(events.rejected)
        assertEquals(listOf(Seen("watchout", "s3cret")), broker.seen)
    }

    @Test
    fun `차가 비밀번호를 요구하면 비밀번호 필요로 알리고 다시 두드리지 않는다`() {
        val broker = broker(login = CarLogin("watchout", "s3cret"))
        val events = connect(broker, login = null)

        assertTrue(events.rejectedLatch.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(false, events.rejected) // 비밀번호 없이 갔다 → "필요해요"
        assertFalse(events.connected.await(0, TimeUnit.SECONDS)) // 붙지 않았다
        // Paho는 3.1.1로 거절되면 그 자리에서 3.1로 한 번 더 해 본다 (그래서 접속이 1~2번).
        // CarLink는 처음 연결이 실패하면 5초마다 다시 해 보는데, 비밀번호로 거절된 뒤에는 하지 않는다
        val tries = broker.seen.size
        Thread.sleep(RETRY_WAIT_MS)
        assertEquals(tries, broker.seen.size)
        assertTrue(tries in 1..2)
    }

    @Test
    fun `저장한 비밀번호가 틀리면 맞지 않아요로 알린다`() {
        val broker = broker(login = CarLogin("watchout", "s3cret"))
        val events = connect(broker, login = CarLogin("watchout", "wrong"))

        assertTrue(events.rejectedLatch.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(true, events.rejected)
        assertFalse(events.connected.await(0, TimeUnit.SECONDS))
    }

    // ── 도우미 ──

    private fun broker(login: CarLogin?) = FakeBroker(login).also { brokers += it }

    private fun connect(broker: FakeBroker, login: CarLogin?): Events {
        val events = Events()
        val car = CarInfo("test-car", "시험 차", "127.0.0.1", broker.port)
        links += CarLink(car, events, login, clock = System::nanoTime).also { it.connect() }
        return events
    }

    private class Events : CarLink.Listener {
        val connected = CountDownLatch(1)
        val rejectedLatch = CountDownLatch(1)

        @Volatile
        var rejected: Boolean? = null

        override fun onConnected() = connected.countDown()
        override fun onDisconnected(reason: String) = Unit
        override fun onCarOnline(online: Boolean) = Unit
        override fun onStatus(json: String) = Unit
        override fun onFallResult(json: String) = Unit
        override fun onSendFailed(reason: String) = Unit
        override fun onLoginRejected(hadLogin: Boolean) {
            rejected = hadLogin
            rejectedLatch.countDown()
        }
    }

    /** 브로커가 받은 접속 하나의 아이디·비밀번호 */
    private data class Seen(val user: String?, val password: String?)

    /** 아이디·비밀번호만 보는 아주 작은 MQTT 3.1.1 브로커 ([login]이 null이면 누구나 받음) */
    private class FakeBroker(private val login: CarLogin?) {
        private val server = ServerSocket(0, 10, InetAddress.getLoopbackAddress())
        val port: Int get() = server.localPort
        val seen: MutableList<Seen> = Collections.synchronizedList(mutableListOf())
        private val sockets: MutableList<Socket> = Collections.synchronizedList(mutableListOf())

        init {
            thread(isDaemon = true, name = "fake-broker") {
                while (!server.isClosed) {
                    val s = try {
                        server.accept()
                    } catch (e: SocketException) {
                        return@thread
                    }
                    sockets += s
                    thread(isDaemon = true) { serve(s) }
                }
            }
        }

        private fun serve(s: Socket) = runCatching {
            val input = DataInputStream(s.getInputStream())
            val out = s.getOutputStream()
            while (true) {
                val type = input.readUnsignedByte() shr 4
                val body = ByteArray(remainingLength(input)).also { input.readFully(it) }
                when (type) {
                    CONNECT -> {
                        val got = parseConnect(body)
                        seen += got
                        val code = when {
                            login == null -> 0
                            got.user == null -> NOT_AUTHORIZED
                            got != Seen(login.user, login.password) -> BAD_LOGIN
                            else -> 0
                        }
                        out.send(byteArrayOf(0x20, 2, 0, code.toByte()))
                        if (code != 0) {
                            s.close()
                            return@runCatching
                        }
                    }
                    SUBSCRIBE -> {
                        val topics = countTopics(body)
                        out.send(byteArrayOf(0x90.toByte(), (2 + topics).toByte(), body[0], body[1]) + ByteArray(topics))
                    }
                    PINGREQ -> out.send(byteArrayOf(0xD0.toByte(), 0))
                    DISCONNECT -> return@runCatching
                    else -> Unit // QoS 0 확인 편지 등은 그냥 받는다
                }
            }
        }

        private fun OutputStream.send(bytes: ByteArray) {
            write(bytes)
            flush()
        }

        private fun remainingLength(input: DataInputStream): Int {
            var value = 0
            var shift = 0
            while (true) {
                val b = input.readUnsignedByte()
                value = value or ((b and 0x7F) shl shift)
                if (b and 0x80 == 0) return value
                shift += 7
            }
        }

        /** CONNECT 본문에서 아이디·비밀번호만 꺼낸다 (3.1.1: 이름 "MQTT", 3.1: "MQIsdp" 모두) */
        private fun parseConnect(body: ByteArray): Seen {
            var i = 0
            fun u16(): Int = ((body[i].toInt() and 0xFF) shl 8 or (body[i + 1].toInt() and 0xFF)).also { i += 2 }
            fun str(): String = u16().let { n -> String(body, i, n, Charsets.UTF_8).also { i += n } }
            str() // 프로토콜 이름
            i += 1 // 수준
            val flags = body[i].toInt() and 0xFF
            i += 1
            u16() // keep-alive
            str() // client id
            if (flags and 0x04 != 0) {
                str() // 유언 토픽
                str() // 유언 내용
            }
            val user = if (flags and 0x80 != 0) str() else null
            val password = if (flags and 0x40 != 0) str() else null
            return Seen(user, password)
        }

        private fun countTopics(body: ByteArray): Int {
            var i = 2 // 패킷 id
            var n = 0
            while (i < body.size) {
                val len = (body[i].toInt() and 0xFF) shl 8 or (body[i + 1].toInt() and 0xFF)
                i += 2 + len + 1 // 토픽 + QoS 한 바이트
                n++
            }
            return n
        }

        fun close() {
            runCatching { server.close() }
            sockets.toList().forEach { runCatching { it.close() } }
        }

        private companion object {
            const val CONNECT = 1
            const val SUBSCRIBE = 8
            const val PINGREQ = 12
            const val DISCONNECT = 14
            const val BAD_LOGIN = 4
            const val NOT_AUTHORIZED = 5
        }
    }

    private companion object {
        const val WAIT_S = 10L

        /** CarLink가 처음 연결 실패 뒤 다시 해 보는 간격(5초)보다 조금 길게 */
        const val RETRY_WAIT_MS = 6_000L
    }
}
