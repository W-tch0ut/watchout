// CarLink 멈춤 먼저 시험 (#216): 답(PUBACK)을 주지 않는 브로커에서도 stop이 앞 메시지를 기다리지 않고 나가는지 본다.
// 확인 편지도 막힌 줄을 기다리지 않고 1초마다 나가는지 본다 (#298).
package com.watchout.mobile.car

import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * QoS 1 보내기는 브로커의 PUBACK을 기다리며 통신 스레드를 잡는다 (실제 10초).
 * 그 사이에 누른 "멈춰"가 줄 뒤에 서면 로봇카가 그만큼 늦게 선다. [FakeMqttBroker]의 ackPublishes=false로 그 상황을 만든다.
 */
class CarLinkStopTest {

    private val car = CarInfo("test-car", "시험 차", "127.0.0.1", 0)
    private val broker = FakeMqttBroker(ackPublishes = false)
    private val cmdTopic = CarProtocol.cmdTopic(car.id)
    private lateinit var link: CarLink

    @AfterEach
    fun tearDown() {
        link.close()
        broker.close()
    }

    @Test
    fun `앞 메시지가 답을 못 받아 막혀 있어도 멈춤은 바로 나간다`() {
        connect(waitMs = LONG_WAIT_MS)
        assertTrue(link.send(cmdTopic, command(CarCommand.APPROACH)))
        waitUntil { broker.payloadsOn(cmdTopic).size == 1 } // 첫 명령은 나갔고 이제 답을 기다리며 막혀 있다

        val sentAt = System.nanoTime()
        assertTrue(link.send(cmdTopic, command(CarCommand.STOP)))
        waitUntil { broker.payloadsOn(cmdTopic).size == 2 }
        val tookMs = (System.nanoTime() - sentAt) / 1_000_000

        assertTrue(broker.payloadsOn(cmdTopic)[1].contains("\"stop\""))
        assertTrue(tookMs < LONG_WAIT_MS / 2, "멈춤이 ${tookMs}ms 걸렸다")
    }

    @Test
    fun `멈춤보다 먼저 줄 섰지만 아직 안 나간 명령은 버리고 낙상 의심은 보낸다`() {
        connect(waitMs = SHORT_WAIT_MS)
        link.send(cmdTopic, command(CarCommand.APPROACH)) // 나가서 답을 기다리며 막힘
        waitUntil { broker.payloadsOn(cmdTopic).size == 1 }
        link.send(cmdTopic, command(CarCommand.GO_HOME)) // 줄 뒤에 섬
        val fall = CarProtocol.fallSuspected(1L, 3f, "sensor")
        link.send(CarProtocol.fallTopic(car.id), fall) // 줄 뒤에 섬 (다른 토픽)
        link.send(cmdTopic, command(CarCommand.STOP))

        // 막힌 첫 보내기가 시간 초과로 풀린 뒤 줄이 다 빠질 때까지 기다린다
        waitUntil { broker.payloadsOn(CarProtocol.fallTopic(car.id)).isNotEmpty() }
        Thread.sleep(SHORT_WAIT_MS)

        val cmds = broker.payloadsOn(cmdTopic)
        assertEquals(2, cmds.size, "보낸 명령: $cmds")
        assertTrue(cmds[0].contains("\"approach\""))
        assertTrue(cmds[1].contains("\"stop\""))
        assertEquals(listOf(fall), broker.payloadsOn(CarProtocol.fallTopic(car.id)))
    }

    @Test
    fun `앞 메시지가 답을 못 받아 막혀 있어도 확인 편지는 1초마다 나간다 (#298)`() {
        connect(waitMs = LONG_WAIT_MS)
        assertTrue(link.send(cmdTopic, command(CarCommand.APPROACH)))
        waitUntil { broker.payloadsOn(cmdTopic).size == 1 } // 첫 명령은 나갔고 이제 답을 기다리며 막혀 있다

        val before = pings().size
        Thread.sleep(3_500) // 막혀 있는 동안 (LONG_WAIT_MS 8초보다 짧게)
        val during = pings().drop(before)

        // 예전에는 편지가 명령과 같은 줄에 서서 8초 동안 하나도 못 나갔다 (2026-12-16 실물 1~5초 끊김)
        assertTrue(during.size >= 2, "막혀 있는 3.5초 동안 나간 편지: ${during.size}통")
        // 차가 간격을 알게 every_ms는 꼭 넣는다 (없으면 차가 12초를 기다린다)
        assertTrue(during.all { it.contains("\"every_ms\":1000") }, "편지: $during")
    }

    private fun pings(): List<String> = synchronized(broker.published) {
        broker.published.filter { it.topic.startsWith("watchout/cars/${car.id}/ping/") }.map { it.payload }
    }

    // ── 도우미 ──

    private fun command(c: CarCommand) = CarProtocol.command(c, "button", gesture = null, ts = 1L)

    private fun connect(waitMs: Long) {
        val connected = CountDownLatch(1)
        val listener = object : CarLink.Listener {
            override fun onConnected() = connected.countDown()
            override fun onDisconnected(reason: String) = Unit
            override fun onCarOnline(online: Boolean) = Unit
            override fun onStatus(json: String) = Unit
            override fun onFallResult(json: String) = Unit
            override fun onSendFailed(reason: String) = Unit
            override fun onLoginRejected(hadLogin: Boolean) = Unit
        }
        link = CarLink(car.copy(port = broker.port), listener, login = null, clock = { System.nanoTime() / 1_000_000 }, waitMs = waitMs)
        link.connect()
        assertTrue(connected.await(WAIT_S, TimeUnit.SECONDS))
    }

    private fun waitUntil(check: () -> Boolean) {
        val until = System.currentTimeMillis() + WAIT_S * 1000
        while (!check()) {
            check(System.currentTimeMillis() < until) { "기다리는 일이 일어나지 않았다" }
            Thread.sleep(20)
        }
    }

    private companion object {
        const val WAIT_S = 10L

        /** 실제 앱처럼 오래 기다리는 연결 (멈춤이 이만큼 기다리지 않는지 본다) */
        const val LONG_WAIT_MS = 8_000L

        /** 줄이 빨리 빠지게 짧게 기다리는 연결 */
        const val SHORT_WAIT_MS = 1_500L
    }
}
