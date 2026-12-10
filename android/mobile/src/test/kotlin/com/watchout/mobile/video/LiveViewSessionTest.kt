// LiveViewSession 시험: 시작·장면 받기·시간 끝에 닫기·나갈 때 stop (#200).
package com.watchout.mobile.video

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestCoroutineScheduler
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

@OptIn(ExperimentalCoroutinesApi::class)
class LiveViewSessionTest {
    private val scheduler = TestCoroutineScheduler()
    private val dispatcher = StandardTestDispatcher(scheduler)

    private class FakeApi(var startError: LiveViewException? = null) : LiveViewApi {
        val frames = MutableStateFlow<LiveFrame?>(null)
        val started = mutableListOf<Pair<String, String>>()
        var stops = 0

        override suspend fun start(patientUid: String, alertId: String): Long {
            started += patientUid to alertId
            startError?.let { throw it }
            return 10_000L
        }

        override suspend fun stop(patientUid: String) {
            stops++
        }

        override fun frames(patientUid: String): Flow<LiveFrame?> = frames
    }

    private fun session(api: FakeApi) = LiveViewSession(
        "p1", "a1", api,
        scope = CoroutineScope(dispatcher),
        background = CoroutineScope(dispatcher),
        clock = { scheduler.currentTime },
        tickMs = 500,
    )

    @Test
    fun `시작하면 장면을 보여 주고 시간이 다 되면 닫고 서버에 알린다`() {
        val api = FakeApi()
        val s = session(api)

        s.start()
        scheduler.runCurrent()
        assertEquals(listOf("p1" to "a1"), api.started)
        assertEquals(10_000L, s.state.value.until)
        assertEquals(LiveViewRules.WAITING, s.state.value.notice)

        api.frames.value = LiveFrame(byteArrayOf(1), 1)
        scheduler.runCurrent()
        assertEquals(LiveFrame(byteArrayOf(1), 1), s.state.value.frame)
        assertNull(s.state.value.notice)

        scheduler.advanceTimeBy(6_000)
        scheduler.runCurrent()
        assertEquals(LiveViewRules.NOT_COMING, s.state.value.notice) // 5초 넘게 새 장이 없다
        assertFalse(s.state.value.closed)

        scheduler.advanceTimeBy(5_000)
        scheduler.runCurrent()
        assertTrue(s.state.value.closed)
        assertEquals(1, api.stops)

        s.leave() // 닫힌 뒤 화면을 떠나도 두 번 알리지 않는다
        scheduler.runCurrent()
        assertEquals(1, api.stops)
    }

    @Test
    fun `끄기를 누르면 바로 닫고 서버에 알린다`() {
        val api = FakeApi()
        val s = session(api)
        s.start()
        scheduler.runCurrent()

        s.close()
        scheduler.runCurrent()

        assertTrue(s.state.value.closed)
        assertEquals(1, api.stops)
    }

    @Test
    fun `서버가 거절하면 까닭을 보여 준다`() {
        val api = FakeApi(startError = LiveViewException("FAILED_PRECONDITION"))
        val s = session(api)

        s.start()
        scheduler.runCurrent()

        assertEquals("실시간 영상은 쓰러짐 확인 뒤 24시간까지만 볼 수 있어요", s.state.value.error)
        assertNull(s.state.value.notice)
        assertFalse(s.state.value.closed)
        s.leave()
        scheduler.runCurrent()
    }

    @Test
    fun `화면을 떠나면 서버에 알린다`() {
        val api = FakeApi()
        val s = session(api)
        s.start()
        scheduler.runCurrent()

        s.leave()
        scheduler.runCurrent()

        assertEquals(1, api.stops)
    }
}
