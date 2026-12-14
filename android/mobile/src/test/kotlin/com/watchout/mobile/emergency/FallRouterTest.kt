// FallRouter 시험 (#216): 보낸 결과에 따른 폰 알림·워치 결과, 보러 오기 기다리기, 로봇카 결과 문구.
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
import com.watchout.gesture.Json
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.car.CheckInQueue
import com.watchout.mobile.car.ForwardResult
import com.watchout.mobile.fakes.FakeAlertRepository
import com.watchout.mobile.fakes.FakeSmsSender
import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.sms.SmsSettings
import com.watchout.mobile.sms.SmsSettingsStore
import com.watchout.mobile.sms.SmsTemplate
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class FallRouterTest {

    private var now = 1_000_000L
    private val settingsStore = object : SmsSettingsStore {
        override fun load() = SmsSettings(name = "홍길동", address = "서울", note = "")
        override fun save(settings: SmsSettings) = Unit
    }
    private val alerts = FakeAlertRepository()
    private val sms = FakeSmsSender()
    private val handler = RobotFallHandler(
        currentUid = { "patient" },
        loadGuardians = { listOf(Guardian("g1", "김딸", "딸", "01000000001")) },
        alertRepo = alerts,
        sms = sms,
        settings = settingsStore,
        clock = { now },
    )
    private val router = FallRouter(handler, CheckInQueue(waitMs = 120_000), clock = { now })

    /** 로봇카로 보낸 것 */
    private val sent = mutableListOf<String>()
    private val connected: (String) -> Boolean = { sent += it; true }
    private val offline: (String) -> Boolean = { false }

    private val fallTs = 1_795_000_000_000L
    private fun fall(source: String = "sensor", ts: Long = fallTs) = CarProtocol.fallSuspected(ts, 3.1f, source)

    // ── 진짜 낙상 의심 ──

    @Test
    fun `보냈으면 로봇카가 확인하러 간다고 알리고 워치에는 돌려주지 않는다`() {
        val route = router.forward(fall(), fromWatch = true, transport = connected)

        assertEquals(ForwardResult.SENT, route.result)
        assertEquals(listOf(fall()), sent)
        assertTrue(route.alert!!.text.endsWith("로봇카가 확인하러 가요"))
        assertNull(route.watchReply)
    }

    @Test
    fun `못 보냈으면 확인하러 간다고 하지 않고 못 간다고 폰과 워치에 알린다`() {
        val route = router.forward(fall(), fromWatch = true, transport = offline)

        assertEquals(ForwardResult.NOT_CONNECTED, route.result)
        val alert = route.alert!!
        assertFalse(alert.text.contains("확인하러 가요"))
        assertTrue(alert.text.contains(FallRouter.NOT_DELIVERED))
        assertEquals(FallRouter.NOT_DELIVERED_TITLE, alert.title)

        val reply = Json.parseFlat(route.watchReply!!)
        assertEquals(false, reply["confirmed"])
        assertEquals(false, reply["delivered"])
        assertEquals(FallRouter.NOT_DELIVERED, reply["msg"])
        assertEquals(fallTs, (reply["ts"] as Number).toLong()) // 워치가 자기 낙상 의심인지 맞춰 본다
        assertEquals(3.1, (reply["impact_g"] as Number).toDouble(), 0.001)
    }

    @Test
    fun `폰 시험 버튼으로 보낸 것은 못 보내도 워치에 돌려주지 않는다`() {
        val route = router.forward(fall(source = FallRouter.SOURCE_PHONE_TEST), fromWatch = false, transport = offline)

        assertEquals(ForwardResult.NOT_CONNECTED, route.result)
        assertNotNull(route.alert)
        assertNull(route.watchReply)
    }

    @Test
    fun `갤럭시 낙상 감지로 온 것은 그렇게 알린다`() {
        val route = router.forward(fall(source = SamsungFallWatcher.SOURCE), fromWatch = true, transport = connected)

        assertTrue(route.alert!!.text.startsWith("갤럭시 워치 낙상 감지"))
    }

    // ── 보러 오기 ──

    @Test
    fun `보러 오기는 로봇카가 한가하면 바로 보내고 폰 알림은 없다`() {
        router.onCarState("idle", connected)
        val route = router.forward(fall(source = CarProtocol.SOURCE_CHECK), fromWatch = true, transport = connected)

        assertEquals(ForwardResult.SENT, route.result)
        assertNull(route.alert)
        assertNull(route.watchReply)
    }

    @Test
    fun `보러 오기는 로봇카가 바쁘면 기다렸다가 한가해지면 보낸다`() {
        router.onCarState("moving", connected)
        val checkIn = fall(source = CarProtocol.SOURCE_CHECK)

        assertEquals(ForwardResult.BUSY, router.forward(checkIn, fromWatch = true, transport = connected).result)
        assertTrue(sent.isEmpty())

        now += 30_000
        assertNull(router.onCarState("moving", connected)) // 아직 바쁘다
        assertEquals("🐶 로봇카가 일을 마쳐서 이제 보러 가요", router.onCarState("arrived", connected))
        assertEquals(listOf(checkIn), sent)
    }

    @Test
    fun `보러 오기는 2분 넘게 바쁘면 버린다`() {
        router.onCarState("moving", connected)
        router.forward(fall(source = CarProtocol.SOURCE_CHECK), fromWatch = true, transport = connected)

        now += router.checkInWaitMs + 1
        assertNotNull(router.expireCheckIn())
        assertNull(router.expireCheckIn()) // 한 번만
        assertNull(router.onCarState("idle", connected))
        assertTrue(sent.isEmpty())
    }

    @Test
    fun `로봇카 연결을 끊으면 상태를 모르니 보러 오기를 기다리지 않고 보내 본다`() {
        router.onCarState("moving", connected)
        router.onCarGone()

        val route = router.forward(fall(source = CarProtocol.SOURCE_CHECK), fromWatch = true, transport = offline)

        assertEquals(ForwardResult.NOT_CONNECTED, route.result)
        assertNull(route.watchReply) // 보러 오기는 조용히
    }

    // ── 로봇카가 못 가면 보호자에게 (#224) ──

    @Test
    fun `워치 낙상을 로봇카로 못 보내면 보호자에게 확인 못 한 낙상 의심으로 알린다`() = runTest {
        val route = router.forward(fall(), fromWatch = true, transport = offline)
        assertTrue(route.alert!!.text.contains(FallRouter.NOTIFYING))

        val done = router.notifyUnchecked(route.unchecked!!)

        assertEquals(FallRouter.UNCHECKED_NOTIFIED_TITLE, done.alert!!.title)
        assertTrue(done.alert!!.text.contains("문자 1명"))
        assertEquals(AlertSource.UNCHECKED, alerts.created.single().second.source)
        assertNull(alerts.created.single().second.photo)
        val text = sms.sent.single().second
        assertTrue(text.startsWith(SmsTemplate.UNCHECKED_HEADER))
        assertTrue(text.contains(SmsTemplate.UNCHECKED_BY))
        assertFalse(text.contains("움직임"))
        assertFalse(text.contains("쓰러짐 확인"))
    }

    @Test
    fun `갤럭시 낙상도 못 보내면 보호자에게 알린다`() {
        val route = router.forward(fall(source = SamsungFallWatcher.SOURCE), fromWatch = true, transport = offline)
        assertNotNull(route.unchecked)
    }

    @Test
    fun `보러 오기와 시험 버튼은 못 보내도 보호자에게 알리지 않는다`() {
        for (source in listOf(CarProtocol.SOURCE_CHECK, "test_button", FallRouter.SOURCE_PHONE_TEST)) {
            val route = router.forward(fall(source = source), fromWatch = true, transport = offline)
            assertNull(route.unchecked, source)
        }
    }

    @Test
    fun `로봇카로 보냈으면 보호자에게 미리 알리지 않는다 (확인 결과를 기다림)`() {
        val route = router.forward(fall(), fromWatch = true, transport = connected)
        assertNull(route.unchecked)
    }

    @Test
    fun `로그인하지 않았으면 보호자에게 못 알렸다고 폰에 남긴다`() = runTest {
        val loggedOut = FallRouter(
            RobotFallHandler({ null }, { emptyList() }, alerts, sms, settingsStore, clock = { now }),
            clock = { now },
        )
        val route = loggedOut.forward(fall(), fromWatch = true, transport = offline)

        val done = loggedOut.notifyUnchecked(route.unchecked!!)

        assertTrue(done.alert!!.text.contains("로그인"))
        assertTrue(sms.sent.isEmpty())
    }

    // ── 로봇카 결과 ──

    @Test
    fun `쓰러짐 확정이면 보호자에게 알렸다고 폰과 워치에 알린다`() = runTest {
        router.forward(fall(), fromWatch = true, transport = connected)

        val route = router.onResult(FallResult(true, "확인", ts = fallTs, moving = false))

        assertEquals("쓰러짐 확인 → 보호자에게 알렸어요", route.alert!!.title)
        assertTrue(route.alert!!.text.contains("문자 1명"))
        val reply = Json.parseFlat(route.watchReply!!)
        assertEquals(true, reply["confirmed"])
        assertEquals("쓰러짐 확인 → 보호자에게 알렸어요", reply["msg"])
    }

    @Test
    fun `보러 왔는데 괜찮았으면 알림 없이 기록과 워치 한 줄만`() = runTest {
        router.forward(fall(source = CarProtocol.SOURCE_CHECK), fromWatch = true, transport = connected)

        val route = router.onResult(FallResult(false, "", ts = fallTs))

        assertEquals(FallRouter.CHECK_OK, route.log)
        assertNull(route.alert)
        assertEquals(FallRouter.CHECK_OK, Json.parseFlat(route.watchReply!!)["msg"])
    }

    @Test
    fun `요청하지 않은 결과는 기록만 하고 워치에도 알리지 않는다`() = runTest {
        val route = router.onResult(FallResult(true, "가짜", ts = 42L))

        assertTrue(route.log.startsWith("⚠"))
        assertNull(route.alert)
        assertNull(route.watchReply)
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `보호자 목록을 못 읽었으면 문자 0명이 아니라 못 읽었다고 적는다`() {
        val text = FallRouter.describe(
            RobotFallOutcome.Notified(alertSaved = true, smsSent = 0, smsFailed = 0, noSmsPermission = false, guardiansLoadFailed = true),
        )

        assertTrue(text.contains("보호자 목록을 못 읽어"))
        assertFalse(text.contains("문자 0명"))
    }

    // ── #257: 로봇카가 판단하지 못함 ──

    private fun unjudged(ts: Long = fallTs) =
        FallResult(false, "카메라로 판단하지 못했어요", ts = ts, impactG = 3.1f, checked = false)

    @Test
    fun `로봇카가 판단하지 못하면 보호자에게 알렸다고 하고 워치에는 실패로 돌려주며 영상 토큰은 넘기지 않는다 (#257)`() = runTest {
        router.forward(fall(), fromWatch = true, transport = connected)

        val route = router.onResult(unjudged())

        assertEquals(FallRouter.UNJUDGED_NOTIFIED_TITLE, route.alert!!.title)
        assertNull(route.outcome) // 출동 영상은 쓰러짐이 확정됐을 때만 (#200)
        val reply = Json.parseFlat(route.watchReply!!)
        assertEquals(false, reply["confirmed"])
        assertEquals(false, reply["delivered"])
        assertEquals(1, sms.sent.size)
    }

    @Test
    fun `보러 왔는데 판단하지 못했으면 조용히 기록만 한다 (#257)`() = runTest {
        router.forward(fall(CarProtocol.SOURCE_CHECK), fromWatch = true, transport = connected)

        val route = router.onResult(unjudged())

        assertEquals(FallRouter.CHECK_UNJUDGED, route.log)
        assertNull(route.alert)
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `폰 시험 낙상이 확정되면 테스트로 알렸다고 한다 (#257)`() = runTest {
        router.forward(fall(CarProtocol.SOURCE_PHONE_TEST), fromWatch = false, transport = connected)

        val route = router.onResult(FallResult(true, "확인", ts = fallTs, impactG = 3.1f))

        assertTrue(route.alert!!.title.contains("테스트"))
        assertEquals(AlertSource.TEST, alerts.created.single().second.source)
    }
}
