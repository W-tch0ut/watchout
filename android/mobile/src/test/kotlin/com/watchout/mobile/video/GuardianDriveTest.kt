// GuardianDrive 시험: 보호자 조이스틱이 Realtime Database에 쓰는 값·때 (#205).
package com.watchout.mobile.video

import com.watchout.mobile.car.DriveControl
import com.watchout.mobile.car.DriveInput
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestCoroutineScheduler
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

@OptIn(ExperimentalCoroutinesApi::class)
class GuardianDriveTest {
    private val scheduler = TestCoroutineScheduler()
    private val dispatcher = StandardTestDispatcher(scheduler)

    private class FakeApi : GuardianDriveApi {
        val writes = mutableListOf<Pair<String, Map<String, Any>>>()
        var fail = false

        override suspend fun write(patientUid: String, value: Map<String, Any>) {
            if (fail) throw LiveViewException("PERMISSION_DENIED")
            writes += patientUid to value
        }
    }

    private fun drive(api: FakeApi, stamp: () -> Long = { scheduler.currentTime }) = GuardianDrive(
        "p1", api,
        scope = CoroutineScope(dispatcher),
        background = CoroutineScope(dispatcher),
        now = { scheduler.currentTime },
        stamp = stamp,
    )

    @Test
    fun `값마다 쓴 때(서버 시계로 맞춘 ms)를 ts로 넣는다 (#258)`() {
        val api = FakeApi()
        val offset = 1_796_000_000_000L
        val d = drive(api, stamp = { offset + scheduler.currentTime })

        d.setInput(DriveInput(y = 1f))
        scheduler.advanceTimeBy(GuardianDrive.SEND_EVERY_MS * 3 - 1)
        scheduler.runCurrent()

        val every = GuardianDrive.SEND_EVERY_MS
        assertEquals(listOf(offset, offset + every, offset + every * 2), api.writes.map { it.second["ts"] })
        assertEquals(setOf("vx", "vy", "wz", "seq", "ts"), api.writes.last().second.keys)
    }

    @Test
    fun `밀고 있는 동안 0_2초마다 seq를 올려 새로 쓴다`() {
        val api = FakeApi()
        val d = drive(api)

        d.setInput(DriveInput(y = 1f))
        scheduler.advanceTimeBy(GuardianDrive.SEND_EVERY_MS * 3 - 1)
        scheduler.runCurrent()

        assertEquals(3, api.writes.size)
        assertEquals("p1", api.writes[0].first)
        assertEquals(listOf(1L, 2L, 3L), api.writes.map { it.second["seq"] })
        assertEquals(DriveControl.MAX_FORWARD_MPS, api.writes[0].second["vx"])
        assertEquals(0.0, api.writes[0].second["vy"])
        assertEquals(0.0, api.writes[0].second["wz"])
    }

    @Test
    fun `손을 떼면 0 속도를 한 번 쓰고 더 쓰지 않는다`() {
        val api = FakeApi()
        val d = drive(api)
        d.setInput(DriveInput(rotate = 1))
        scheduler.runCurrent()

        d.setInput(DriveInput())
        scheduler.advanceTimeBy(5_000)
        scheduler.runCurrent()

        val last = api.writes.last().second
        assertEquals(0.0, last["vx"])
        assertEquals(0.0, last["wz"])
        val count = api.writes.size
        scheduler.advanceTimeBy(5_000)
        scheduler.runCurrent()
        assertEquals(count, api.writes.size)
    }

    @Test
    fun `가운데(떨림)만 만지면 아무것도 쓰지 않는다`() {
        val api = FakeApi()
        drive(api).setInput(DriveInput(x = 0.05f, y = 0.05f))
        scheduler.advanceTimeBy(1_000)
        scheduler.runCurrent()
        assertTrue(api.writes.isEmpty())
    }

    @Test
    fun `화면을 떠나면 움직이던 중이면 0 속도를 쓴다`() {
        val api = FakeApi()
        val d = drive(api)
        d.setInput(DriveInput(y = -1f))
        scheduler.runCurrent()

        d.release()
        scheduler.advanceTimeBy(1_000)
        scheduler.runCurrent()

        assertEquals(0.0, api.writes.last().second["vx"])
        assertEquals(2, api.writes.size)
    }

    @Test
    fun `1분 넘게 밀어도 잠기지 않고 계속 쓴다 (보는 동안만 쓰는 화면)`() {
        val api = FakeApi()
        val d = drive(api)
        d.setInput(DriveInput(y = 1f))
        scheduler.advanceTimeBy(DriveControl.MANUAL_IDLE_MS + 1_000)
        scheduler.runCurrent()
        assertEquals(DriveControl.MAX_FORWARD_MPS, api.writes.last().second["vx"])
    }

    @Test
    fun `쓰기가 거절되면 failed로 알리고, 다시 되면 지운다`() {
        val api = FakeApi().apply { fail = true }
        val d = drive(api)
        d.setInput(DriveInput(y = 1f))
        scheduler.runCurrent()
        assertTrue(d.failed.value)

        api.fail = false
        scheduler.advanceTimeBy(GuardianDrive.SEND_EVERY_MS)
        scheduler.runCurrent()
        assertFalse(d.failed.value)
    }
}
