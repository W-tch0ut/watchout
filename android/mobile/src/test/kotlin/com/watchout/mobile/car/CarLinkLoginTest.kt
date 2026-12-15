// CarLink 아이디·비밀번호 접속 시험 (#189): 시험 안에 띄운 작은 MQTT 브로커에 진짜 Paho로 붙어 본다.
package com.watchout.mobile.car

import com.watchout.gesture.CarInfo
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * 차 브로커(mosquitto)에 비밀번호를 걸었을 때 폰이 어떻게 되는지 본다.
 * 실제 차는 비밀번호를 걸지 않아서(팀 결정) 이 시험이 그 기능을 확인하는 곳이다.
 * 브로커는 시험용 [FakeMqttBroker] (CONNECT의 아이디·비밀번호를 보고 CONNACK 0·4·5로 답한다).
 */
class CarLinkLoginTest {

    private val brokers = mutableListOf<FakeMqttBroker>()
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
        assertEquals(listOf(FakeMqttBroker.Seen(null, null)), broker.seen)
    }

    @Test
    fun `맞는 아이디·비밀번호로 접속에 넣어 보내고 붙는다`() {
        val broker = broker(login = CarLogin("watchout", "s3cret"))
        val events = connect(broker, login = CarLogin("watchout", "s3cret"))

        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))
        assertNull(events.rejected)
        assertEquals(listOf(FakeMqttBroker.Seen("watchout", "s3cret")), broker.seen)
    }

    @Test
    fun `차가 비밀번호를 요구하면 비밀번호 필요로 알리고 다시 두드리지 않는다`() {
        val broker = broker(login = CarLogin("watchout", "s3cret"))
        val events = connect(broker, login = null)

        assertTrue(events.rejectedLatch.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(false, events.rejected) // 비밀번호 없이 갔다 → "필요해요"
        assertFalse(events.connected.await(0, TimeUnit.SECONDS)) // 붙지 않았다
        // Paho는 3.1.1로 거절되면 그 자리에서 3.1로 한 번 더 해 본다 (그래서 접속이 1~2번).
        // CarLink는 연결이 실패하면 1초부터 점점 길게 기다리며 다시 해 보는데, 비밀번호로 거절된 뒤에는 하지 않는다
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

    private fun broker(login: CarLogin?) = FakeMqttBroker(login).also { brokers += it }

    private fun connect(broker: FakeMqttBroker, login: CarLogin?): Events {
        val events = Events()
        val car = CarInfo("test-car", "시험 차", "127.0.0.1", broker.port)
        links += CarLink(car, events, login, clock = { System.nanoTime() / 1_000_000 }).also { it.connect() }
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

    private companion object {
        const val WAIT_S = 10L

        /** CarLink가 연결 실패 뒤 다시 해 보는 처음 몇 번(1·2초)보다 길게 */
        const val RETRY_WAIT_MS = 6_000L
    }
}
