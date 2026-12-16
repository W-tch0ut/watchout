// 🆘 빨간 낙상 화면 시험 (#275): 언제 열고, 결과로 무엇을 쓰고, 버튼을 누르면 무엇을 하나 (FallAlarm·FallAlarmActions).
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
import com.watchout.mobile.alert.CloseReason
import com.watchout.mobile.car.CheckInQueue
import com.watchout.mobile.fakes.FakeAlertRepository
import com.watchout.mobile.fakes.FakeSmsSender
import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.sms.SmsSettings
import com.watchout.mobile.sms.SmsSettingsStore
import com.watchout.mobile.ui.FallAlarmText
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class FallAlarmTest {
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
    private val alarm = FallAlarm { now }
    private val closeWatch = SituationCloseWatch()

    private var carConnected = true
    private var goHomeSent = 0
    private val closedAlerts = mutableListOf<Pair<String, CloseReason>>()
    private val logs = mutableListOf<String>()
    private val actions = FallAlarmActions(
        alarm = alarm,
        handler = handler,
        closeWatch = closeWatch,
        sendGoHome = {
            if (carConnected) goHomeSent++
            carConnected
        },
        closeAlert = { id, reason ->
            closedAlerts += id to reason
            true
        },
        log = { logs += it },
    )

    private val ts = 1_795_000_000_000L
    private fun fall(source: String = CarProtocol.SOURCE_SENSOR) = CarProtocol.fallSuspected(ts, 3.1f, source)

    private fun forward(json: String, connected: Boolean = true) {
        alarm.onForwarded(json, router.forward(json, fromWatch = true) { connected })
    }

    @Test
    fun `낙상 의심을 로봇카로 보내면 빨간 화면이 열린다`() {
        forward(fall())

        val s = alarm.state.value!!
        assertEquals(FallAlarm.TITLE, s.title)
        assertEquals(FallAlarm.CHECKING, s.detail)
        assertEquals(now, s.startedAt)
    }

    @Test
    fun `낙상 화면 중에는 멈춤 말고 어떤 명령도 보내지 않는다`() {
        val call = """{"cmd":"approach","target":"user","source":"button"}"""
        val drive = """{"cmd":"drive","vx":0.2,"vy":0,"wz":0}"""
        val stop = """{"cmd":"stop","source":"button"}"""
        val estop = """{"cmd":"stop","emergency":true}"""
        assertFalse(alarm.blocks(call)) // 화면이 없으면 다 보낸다

        forward(fall())
        assertTrue(alarm.blocks(call))
        assertTrue(alarm.blocks(drive))
        assertTrue(alarm.blocks("깨진 글"))
        assertFalse(alarm.blocks(stop))
        assertFalse(alarm.blocks(estop))

        alarm.close()
        assertFalse(alarm.blocks(call))
    }

    @Test
    fun `보러 오기는 조용히 오는 것이라 화면을 열지 않는다`() {
        forward(fall(CarProtocol.SOURCE_CHECK))
        assertNull(alarm.state.value)
    }

    @Test
    fun `로봇카에 못 보냈어도 열고 못 간다고 쓴다`() {
        forward(fall(), connected = false)
        assertTrue(alarm.state.value!!.detail.contains(FallRouter.NOT_DELIVERED))
    }

    @Test
    fun `시험 버튼 낙상은 테스트로 표시한다`() {
        forward(fall(CarProtocol.SOURCE_PHONE_TEST))
        assertTrue(alarm.state.value!!.test)
    }

    @Test
    fun `쓰러짐이 확인되면 보호자에게 알렸다고 바꾸고 알림 id를 기억한다`() = runTest {
        forward(fall())
        alarm.onUpdate(router.onResult(FallResult(true, "확인", ts = ts, moving = false)))

        val s = alarm.state.value!!
        assertEquals("🆘 보호자에게 알렸어요", s.title)
        assertNotNull(s.alertId)
        assertEquals(now, s.startedAt) // 처음 받은 시각 그대로
    }

    @Test
    fun `닫힌 뒤 온 결과로는 다시 열지 않는다`() = runTest {
        forward(fall())
        alarm.close()
        alarm.onUpdate(router.onResult(FallResult(true, "확인", ts = ts)))
        assertNull(alarm.state.value)
    }

    @Test
    fun `확인 중에 상황 종료를 누르면 화면을 닫고 로봇카를 집으로 보내고 뒤늦은 결과는 보호자에게 알리지 않는다`() = runTest {
        forward(fall())

        val msg = actions.finish(CloseReason.ENDED)

        assertTrue(msg!!.startsWith("✅"))
        assertNull(alarm.state.value)
        assertEquals(1, goHomeSent)
        assertTrue(closedAlerts.isEmpty()) // 아직 보호자 알림이 없었다
        assertTrue(logs.single().contains("팔 접고 집으로"))

        val late = router.onResult(FallResult(true, "확인", ts = ts))
        assertNull(late.alertId)
        assertTrue(alerts.created.isEmpty()) // 워치 [괜찮아요]처럼 알리지 않는다
    }

    @Test
    fun `알린 뒤 직접 신고를 누르면 그 알림에 신고를 남기고 이 폰 마무리로 로봇카에 또 보내지 않는다`() = runTest {
        forward(fall())
        alarm.onUpdate(router.onResult(FallResult(true, "확인", ts = ts)))
        val id = alarm.state.value!!.alertId!!

        val msg = actions.finish(CloseReason.REPORTED)

        assertTrue(msg!!.contains("시뮬레이션"))
        assertEquals(listOf(id to CloseReason.REPORTED), closedAlerts)
        assertTrue(logs.first().contains("119에 신고했어요 (시뮬레이션"))
        // 남긴 마무리가 목록으로 돌아와도 SituationCloseWatch는 다시 보내지 않는다
        val closed = alerts.observeNow("patient").first { it.id == id }
            .copy(closedReason = CloseReason.REPORTED, closedAtMillis = now)
        assertTrue(closeWatch.take(listOf(closed), now).isEmpty())
    }

    @Test
    fun `두 번 눌러도 한 번만 한다`() = runTest {
        forward(fall())
        actions.finish(CloseReason.ENDED)
        assertNull(actions.finish(CloseReason.ENDED))
        assertEquals(1, goHomeSent)
    }

    @Test
    fun `로봇카에 연결되지 않았으면 기록에 못 보냈다고 남긴다`() = runTest {
        carConnected = false
        forward(fall(), connected = false)
        actions.finish(CloseReason.ENDED)
        assertTrue(logs.single().contains("보내지 못했어요"))
    }

    @Test
    fun `보호자가 그 알림을 마무리하면 환자 화면도 닫힌다`() = runTest {
        forward(fall())
        alarm.onUpdate(router.onResult(FallResult(true, "확인", ts = ts)))
        alarm.onClosedByGuardian("다른 알림")
        assertNotNull(alarm.state.value)
        alarm.onClosedByGuardian(alarm.state.value!!.alertId!!)
        assertNull(alarm.state.value)
    }

    @Test
    fun `화면 글 - 지난 시간과 확인 창 (직접 신고는 시뮬레이션)`() {
        assertEquals("방금", FallAlarmText.ago(30_000))
        assertEquals("3분 전", FallAlarmText.ago(3 * 60_000))
        assertEquals("1시간 5분 전", FallAlarmText.ago(65 * 60_000))
        assertEquals("2시간 전", FallAlarmText.ago(120 * 60_000))
        assertTrue(FallAlarmText.confirm(CloseReason.REPORTED, patient = true, name = "").text.contains("실제 119에는 연락하지 않아요"))
        assertEquals("괜찮으세요?", FallAlarmText.confirm(CloseReason.ENDED, patient = true, name = "").title)
        assertTrue(FallAlarmText.confirm(CloseReason.ENDED, patient = false, name = "엄마").text.contains("엄마님"))
    }
}
