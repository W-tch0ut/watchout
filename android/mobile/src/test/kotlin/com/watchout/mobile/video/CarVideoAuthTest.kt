// CarVideoAuth 시험: 쓰러짐 확정 + 알림 저장 때만 토큰을 받아 차에 넘기고, 토큰은 기록에 남기지 않는다 (#200).
package com.watchout.mobile.video

import com.watchout.gesture.Json
import com.watchout.mobile.emergency.IgnoreReason
import com.watchout.mobile.emergency.RobotFallOutcome
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class CarVideoAuthTest {
    private val logs = mutableListOf<String>()
    private val published = mutableListOf<String>()
    private val asked = mutableListOf<String>()
    private var token: suspend (String) -> String? = { "SECRET-TOKEN" }
    private var config: VideoConfig? = VideoConfig("api", "bucket.appspot.com", "https://db.example")
    private var uid: String? = "patient1"
    private var connected = true

    private val auth = CarVideoAuth(
        currentUid = { uid },
        fetchToken = { id -> asked += id; token(id) },
        config = { config },
        log = { logs += it },
    )

    private fun notified(alertId: String?) = RobotFallOutcome.Notified(alertSaved = true, smsSent = 1, smsFailed = 0, noSmsPermission = false, alertId = alertId)

    private fun run(outcome: RobotFallOutcome, ts: Long? = 1_796_000_000_000) = runBlocking {
        auth.onFallOutcome(outcome, ts) { published += it; connected }
    }

    @Test
    fun `확정되고 알림을 저장했으면 그 알림의 토큰을 차에 넘긴다`() {
        assertTrue(run(notified("a1")))

        assertEquals(listOf("a1"), asked)
        val m = Json.parseFlat(published.single())
        assertEquals("SECRET-TOKEN", m["token"])
        assertEquals("api", m["api_key"])
        assertEquals("bucket.appspot.com", m["bucket"])
        assertEquals("https://db.example", m["db_url"])
        assertEquals("patient1", m["patient"])
        assertEquals("a1", m["alert"])
        assertEquals(1_796_000_000_000L, m["ts"])
        assertEquals(listOf(CarVideoAuth.READY), logs)
    }

    @Test
    fun `확정이 아니거나 알림을 저장하지 못했으면 아무것도 하지 않는다`() {
        for (o in listOf(
            RobotFallOutcome.NotConfirmed,
            RobotFallOutcome.NotSignedIn,
            RobotFallOutcome.Ignored(IgnoreReason.STALE),
            notified(null),
        )) {
            assertFalse(run(o), o.toString())
        }
        assertTrue(asked.isEmpty())
        assertTrue(published.isEmpty())
        assertTrue(logs.isEmpty())
    }

    @Test
    fun `토큰 받기가 실패하면 한 줄만 남기고 토큰·까닭은 적지 않는다`() {
        token = { error("token=SECRET-TOKEN") }

        assertFalse(run(notified("a1")))

        assertEquals(listOf(CarVideoAuth.FAILED), logs)
        assertTrue(published.isEmpty())
    }

    @Test
    fun `설정·로그인·시각·토큰 중 하나라도 없으면 보내지 않는다`() {
        config = null
        assertFalse(run(notified("a1")))
        config = VideoConfig("api", "b", "d")
        uid = null
        assertFalse(run(notified("a1")))
        uid = "patient1"
        assertFalse(run(notified("a1"), ts = null))
        token = { "" }
        assertFalse(run(notified("a1")))

        assertTrue(published.isEmpty())
        assertEquals(List(4) { CarVideoAuth.FAILED }, logs)
    }

    @Test
    fun `로봇카에 못 보냈으면 실패로 남긴다`() {
        connected = false

        assertFalse(run(notified("a1")))

        assertEquals(1, logs.size)
        assertTrue(logs.single().startsWith(CarVideoAuth.FAILED))
        assertFalse(logs.single().contains("SECRET"))
    }
}
