// 시험 안에 띄우는 아주 작은 MQTT 3.1.1 브로커 (#189·#216). CarLink를 진짜 Paho로 붙여 볼 때 쓴다.
package com.watchout.mobile.car

import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.Collections
import kotlin.concurrent.thread

/**
 * 시험에 필요한 만큼만 하는 MQTT 3.1.1 브로커.
 *
 * - CONNECT를 읽고 아이디·비밀번호를 보고 CONNACK(0 성공, 4 틀림, 5 권한 없음)으로 답한다 ([login]이 null이면 누구나 받음).
 * - 붙은 뒤 SUBSCRIBE에는 SUBACK, PINGREQ에는 PINGRESP로 답한다.
 * - PUBLISH는 [published]에 남긴다. [ackPublishes]가 false면 QoS 1에도 PUBACK을 보내지 않는다
 *   (답이 늦는 브로커 흉내: 폰의 보내기가 답을 기다리며 막힌다, #216).
 * - 받은 메시지를 구독자에게 돌려주지는 않는다.
 */
class FakeMqttBroker(private val login: CarLogin? = null, private val ackPublishes: Boolean = true) {
    /** 브로커가 받은 접속 하나의 아이디·비밀번호 */
    data class Seen(val user: String?, val password: String?)

    /** 브로커가 받은 메시지 하나 */
    data class Published(val topic: String, val payload: String)

    private val server = ServerSocket(0, 10, InetAddress.getLoopbackAddress())
    val port: Int get() = server.localPort
    val seen: MutableList<Seen> = Collections.synchronizedList(mutableListOf())
    val published: MutableList<Published> = Collections.synchronizedList(mutableListOf())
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
            val first = input.readUnsignedByte()
            val type = first shr 4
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
                PUBLISH -> {
                    val qos = (first shr 1) and 0x03
                    val topicLen = (body[0].toInt() and 0xFF) shl 8 or (body[1].toInt() and 0xFF)
                    val topic = String(body, 2, topicLen, Charsets.UTF_8)
                    var i = 2 + topicLen
                    val id = if (qos > 0) byteArrayOf(body[i], body[i + 1]).also { i += 2 } else null
                    published += Published(topic, String(body, i, body.size - i, Charsets.UTF_8))
                    if (id != null && ackPublishes) out.send(byteArrayOf(0x40, 2, id[0], id[1]))
                }
                PINGREQ -> out.send(byteArrayOf(0xD0.toByte(), 0))
                DISCONNECT -> return@runCatching
                else -> Unit
            }
        }
    }

    /** [topic]으로 받은 메시지 내용들 (받은 순서) */
    fun payloadsOn(topic: String): List<String> = synchronized(published) { published.filter { it.topic == topic }.map { it.payload } }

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
        const val PUBLISH = 3
        const val SUBSCRIBE = 8
        const val PINGREQ = 12
        const val DISCONNECT = 14
        const val BAD_LOGIN = 4
        const val NOT_AUTHORIZED = 5
    }
}
