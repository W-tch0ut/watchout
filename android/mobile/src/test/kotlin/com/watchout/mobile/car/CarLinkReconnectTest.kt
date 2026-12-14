// CarLink 다시 붙기 시험 (#260): 차 주소가 바뀌면 방송으로 다시 찾아 붙는지, 다시 붙을 때 비밀번호 거절도 알리는지.
package com.watchout.mobile.car

import com.watchout.gesture.CarInfo
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.net.InetAddress
import java.net.ServerSocket
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * 시험용 [FakeMqttBroker]에 진짜 Paho로 붙는다. 공유기를 다시 켜 차 IP가 바뀐 상황은
 * "처음 브로커를 닫고, 다시 찾기([CarFinder])가 다른 포트의 브로커를 알려 줌"으로 흉내 낸다.
 */
class CarLinkReconnectTest {

    private val brokers = mutableListOf<FakeMqttBroker>()
    private val links = mutableListOf<CarLink>()

    @AfterEach
    fun tearDown() {
        links.forEach { it.close() }
        brokers.forEach { it.close() }
    }

    @Test
    fun `옛 주소로 안 붙으면 같은 차를 다시 찾아 새 주소로 붙는다`() {
        val moved = broker()
        val events = Events()
        val finder = finderOf(car.copy(port = moved.port), car.copy(id = "other-car", port = 1))
        connect(car.copy(port = deadPort()), events, finder)

        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(listOf(car.copy(port = moved.port)), events.moved)
    }

    @Test
    fun `붙어 있다가 끊기면 Paho에 맡기지 않고 다시 찾아 붙는다`() {
        val first = broker()
        val events = Events(connections = 2)
        val second = broker()
        connect(car.copy(port = first.port), events, finderOf(car.copy(port = second.port)))
        waitUntil { events.connectedCount.get() == 1 }

        first.close() // 공유기를 다시 켰다: 옛 주소는 이제 없다
        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(1, second.seen.size)
        assertEquals(listOf(car.copy(port = second.port)), events.moved)
    }

    @Test
    fun `다시 붙을 때 비밀번호로 거절되면 처음 연결과 같이 알리고 더 두드리지 않는다`() {
        val first = broker()
        val locked = broker(login = CarLogin("watchout", "s3cret"))
        val events = Events()
        connect(car.copy(port = first.port), events, finderOf(car.copy(port = locked.port)))
        assertTrue(events.connected.await(WAIT_S, TimeUnit.SECONDS))

        first.close()
        assertTrue(events.rejected.await(WAIT_S, TimeUnit.SECONDS))
        assertEquals(listOf(false), events.rejectedWith) // 비밀번호 없이 갔다 → "필요해요" 팝업
        val tries = locked.seen.size
        Thread.sleep(RETRY_WAIT_MS)
        assertEquals(tries, locked.seen.size)
    }

    @Test
    fun `다시 붙기는 점점 길게 기다리고 상한을 넘지 않는다`() {
        val delays = (1..8).map { CarLink.retryDelayMs(it) }
        assertEquals(listOf(1_000L, 2_000L, 4_000L, 8_000L, 16_000L, 20_000L, 20_000L, 20_000L), delays)
        assertEquals(20_000L, CarLink.retryDelayMs(1_000)) // 오래 실패해도 넘치지 않는다
    }

    // ── 도우미 ──

    private val car = CarInfo("test-car", "시험 차", "127.0.0.1", 0)

    /** 다시 찾기를 빨리 해 보게 짧은 시간 */
    private val fast = CarLink.Timing(retryMinMs = 500, retryMaxMs = 1_000, rediscoverAfterMs = 1_000, rediscoverEveryMs = 1_000)

    private fun broker(login: CarLogin? = null) = FakeMqttBroker(login).also { brokers += it }

    private fun finderOf(vararg cars: CarInfo) = CarFinder { cars.toList() }

    private fun connect(target: CarInfo, events: Events, finder: CarFinder) {
        links += CarLink(target, events, login = null, clock = { System.nanoTime() / 1_000_000 }, finder = finder, timing = fast)
            .also { it.connect() }
    }

    /** 아무도 듣지 않는 포트 (옛 주소) */
    private fun deadPort(): Int = ServerSocket(0, 1, InetAddress.getLoopbackAddress()).use { it.localPort }

    private fun waitUntil(check: () -> Boolean) {
        val until = System.currentTimeMillis() + WAIT_S * 1000
        while (!check()) {
            check(System.currentTimeMillis() < until) { "기다리는 일이 일어나지 않았다" }
            Thread.sleep(20)
        }
    }

    private class Events(connections: Int = 1) : CarLink.Listener {
        val connected = CountDownLatch(connections)
        val connectedCount = AtomicInteger()
        val rejected = CountDownLatch(1)
        val rejectedWith: MutableList<Boolean> = Collections.synchronizedList(mutableListOf())
        val moved: MutableList<CarInfo> = Collections.synchronizedList(mutableListOf())

        override fun onConnected() {
            connectedCount.incrementAndGet()
            connected.countDown()
        }

        override fun onDisconnected(reason: String) = Unit
        override fun onCarOnline(online: Boolean) = Unit
        override fun onStatus(json: String) = Unit
        override fun onFallResult(json: String) = Unit
        override fun onSendFailed(reason: String) = Unit
        override fun onLoginRejected(hadLogin: Boolean) {
            rejectedWith += hadLogin
            rejected.countDown()
        }

        override fun onCarMoved(car: CarInfo) {
            moved += car
        }
    }

    private companion object {
        const val WAIT_S = 15L

        /** 거절 뒤 다시 두드리는지 볼 시간 (시험 다시 붙기 간격 0.5~1초보다 길게) */
        const val RETRY_WAIT_MS = 3_000L
    }
}
