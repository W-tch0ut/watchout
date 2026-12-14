// RobotFallHandler 시험: 맞는 결과만 받기, 확정 때 알림·문자, 사진 읽기 (#45·#78).
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
import com.watchout.mobile.alert.AlertPhoto
import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.fakes.FakeAlertRepository
import com.watchout.mobile.fakes.FakeSmsSender
import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.sms.SmsSettings
import com.watchout.mobile.sms.SmsSettingsStore
import com.watchout.mobile.sms.SmsTemplate
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.currentTime
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.ZoneId
import java.util.Base64

class RobotFallHandlerTest {

    private val alerts = FakeAlertRepository()
    private val sms = FakeSmsSender()
    private var uid: String? = "patient"
    private var now = 1_000_000L
    private val guardians = listOf(
        Guardian("g1", "김딸", "딸", "01000000001"),
        Guardian("g2", "김아들", "아들", "01000000002"),
    )
    private val settings = object : SmsSettingsStore {
        override fun load() = SmsSettings(name = "홍길동", address = "서울시 어딘가", note = "")
        override fun save(settings: SmsSettings) = Unit
    }

    /** 보호자 목록 읽기가 앞으로 몇 번 더 실패할지 (#216) */
    private var guardianFailures = 0
    private var guardianLoads = 0

    private val handler = RobotFallHandler(
        currentUid = { uid },
        loadGuardians = {
            guardianLoads++
            if (guardianFailures-- > 0) error("offline")
            guardians
        },
        alertRepo = alerts,
        sms = sms,
        settings = settings,
        clock = { now },
        zone = ZoneId.of("Asia/Seoul"),
    )

    private val fallTs = 1_795_000_000_000L
    private val photoB64 = Base64.getEncoder().encodeToString(byteArrayOf(1, 2, 3))

    /** 폰이 로봇카로 낙상 의심을 보냈다 */
    private fun forward(ts: Long = fallTs) = handler.onFallForwarded(CarProtocol.fallSuspected(ts, 3.2f, "sensor"))

    private fun confirmed(ts: Long? = fallTs, moving: Boolean? = false, photo: String? = photoB64) =
        FallResult(true, "로봇카 카메라로 쓰러짐 확인", ts = ts, impactG = 3.2f, moving = moving, photoB64 = photo)

    @Test
    fun `쓰러짐 확정이면 사진 붙은 앱 알림과 보호자 전원 문자를 보낸다`() = runBlocking {
        forward()

        val outcome = handler.onResult(confirmed())

        assertEquals(RobotFallOutcome.Notified(alertSaved = true, smsSent = 2, smsFailed = 0, noSmsPermission = false, alertId = "a1"), outcome)
        val (savedUid, alert) = alerts.created.single()
        assertEquals("patient", savedUid)
        assertEquals(AlertSource.ROBOT, alert.source)
        assertEquals(false, alert.moving)
        assertEquals(AlertPhoto(byteArrayOf(1, 2, 3)), alert.photo)

        assertEquals(listOf("01000000001", "01000000002"), sms.sent.map { it.first })
        val text = sms.sent.first().second
        assertTrue(text.startsWith("[WatchOut] 낙상사고가 일어났습니다."))
        assertTrue(text.contains("- 대상: 홍길동"))
        assertTrue(text.contains("- 장소: 서울시 어딘가"))
        assertTrue(text.contains("- 움직임: 없음"))
        assertTrue(text.contains("워치 충격 3.2g"))
        assertTrue(text.contains("사진은 WatchOut 앱")) // 사진은 문자로 보내지 않는다
        assertTrue(sms.sent.none { it.first == "119" })
    }

    @Test
    fun `갤럭시 워치 낙상 감지로 시작됐으면 문자에 충격값 대신 그렇게 적는다 (#45)`() = runBlocking {
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs, 0f, "samsung"))

        handler.onResult(confirmed())

        val text = sms.sent.first().second
        assertTrue(text.contains("- 상황: 갤럭시 워치 낙상 감지, 30초간 응답 없음, 로봇카 카메라로 쓰러짐 확인"))
        assertTrue(!text.contains("워치 충격"))
    }

    @Test
    fun `쿵 보러 오기는 어디서 왔는지 알고, 쓰러져 있으면 그렇게 적어 알린다 (#45)`() = runBlocking {
        assertEquals(null, handler.pendingSource(fallTs))
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs, 2.6f, CarProtocol.SOURCE_CHECK))
        assertEquals(CarProtocol.SOURCE_CHECK, handler.pendingSource(fallTs))

        handler.onResult(confirmed())

        assertEquals(null, handler.pendingSource(fallTs)) // 한 번 처리하면 잊는다
        assertTrue(sms.sent.first().second.contains("- 상황: 워치에 큰 충격(쿵)이 있어 로봇카가 보러 감"))
    }

    @Test
    fun `쿵 보러 왔는데 괜찮으면 아무것도 보내지 않는다 (#45)`() = runBlocking {
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs, 2.6f, CarProtocol.SOURCE_CHECK))

        val outcome = handler.onResult(confirmed().copy(confirmed = false, photoB64 = null))

        assertEquals(RobotFallOutcome.NotConfirmed, outcome)
        assertTrue(sms.sent.isEmpty())
        assertTrue(alerts.created.isEmpty())
    }

    @Test
    fun `로봇카가 쓰러진 모습을 못 봤으면 아무것도 보내지 않는다`() = runBlocking {
        forward()

        val outcome = handler.onResult(FallResult(false, "쓰러진 모습이 보이지 않았어요", ts = fallTs))

        assertEquals(RobotFallOutcome.NotConfirmed, outcome)
        assertTrue(alerts.created.isEmpty())
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `폰이 요청하지 않은 결과는 가짜일 수 있어서 무시한다`() = runBlocking {
        val outcome = handler.onResult(confirmed())

        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.NOT_REQUESTED), outcome)
        assertTrue(alerts.created.isEmpty())
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `낙상 시각이 다르거나 없으면 무시한다`() = runBlocking {
        forward()
        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.TS_MISMATCH), handler.onResult(confirmed(ts = fallTs + 1)))
        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.TS_MISMATCH), handler.onResult(confirmed(ts = null)))
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `5분이 지나 온 결과는 무시한다`() = runBlocking {
        forward()
        now += RobotFallHandler.MAX_WAIT_MILLIS + 1

        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.STALE), handler.onResult(confirmed()))
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `보러 오는 중에 진짜 낙상 의심을 또 보내도 먼저 것의 결과를 받고 뒤 것도 같이 정리한다`() = runBlocking {
        // 2026-12-07 재현: check를 확인하는 중에 5초 뒤 samsung을 보내면 check 결과가 "다른 낙상"으로 버려졌다.
        // 로봇카는 확인 중에 온 뒤 것을 버리고(지금 확인이 같은 사람을 봄, 2026-12-08 팀 결정 #181) 먼저 것만 답한다
        val checkTs = fallTs
        val realTs = fallTs + 5_000
        handler.onFallForwarded(CarProtocol.fallSuspected(checkTs, 2.6f, CarProtocol.SOURCE_CHECK))
        handler.onFallForwarded(CarProtocol.fallSuspected(realTs, 0f, "samsung"))
        assertEquals(CarProtocol.SOURCE_CHECK, handler.pendingSource(checkTs))
        assertEquals("samsung", handler.pendingSource(realTs))

        // 로봇카가 먼저 온 check에 "쓰러짐 확인"으로 답하면 알린다
        val outcome = handler.onResult(confirmed(ts = checkTs))
        assertTrue(outcome is RobotFallOutcome.Notified)
        assertEquals(null, handler.pendingSource(checkTs))
        assertEquals(null, handler.pendingSource(realTs)) // 뒤 것은 이 확인으로 같이 끝났다

        // 그래서 뒤 것의 결과가 따로 와도 다시 알리지 않는다
        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.NOT_REQUESTED), handler.onResult(confirmed(ts = realTs)))
    }

    @Test
    fun `결과보다 먼저 보낸 낙상 의심은 남겨 둔다`() = runBlocking {
        forward(fallTs)
        forward(fallTs + 5_000)

        assertTrue(handler.onResult(confirmed(ts = fallTs + 5_000)) is RobotFallOutcome.Notified)
        assertEquals("sensor", handler.pendingSource(fallTs))
    }

    @Test
    fun `기다리는 낙상 의심이 너무 많으면 가장 오래된 것부터 잊는다`() = runBlocking {
        repeat(RobotFallHandler.MAX_PENDING + 1) { forward(fallTs + it) }

        assertEquals(null, handler.pendingSource(fallTs))
        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.TS_MISMATCH), handler.onResult(confirmed(ts = fallTs)))
        assertTrue(handler.onResult(confirmed(ts = fallTs + 1)) is RobotFallOutcome.Notified)
    }

    @Test
    fun `결과를 받을 때 5분 넘게 기다린 다른 낙상 의심은 정리한다`() = runBlocking {
        forward(fallTs)
        now += RobotFallHandler.MAX_WAIT_MILLIS + 1
        forward(fallTs + 1)

        assertTrue(handler.onResult(confirmed(ts = fallTs + 1)) is RobotFallOutcome.Notified)
        assertEquals(null, handler.pendingSource(fallTs))
    }

    @Test
    fun `같은 결과가 두 번 와도 한 번만 알린다`() = runBlocking {
        forward()
        handler.onResult(confirmed())

        assertEquals(RobotFallOutcome.Ignored(IgnoreReason.NOT_REQUESTED), handler.onResult(confirmed()))
        assertEquals(1, alerts.created.size)
        assertEquals(2, sms.sent.size)
    }

    @Test
    fun `로그인하지 않았으면 알리지 못했다고 알려준다`() = runBlocking {
        uid = null
        forward()

        assertEquals(RobotFallOutcome.NotSignedIn, handler.onResult(confirmed()))
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `알림 저장이 실패해도 문자는 보낸다`() = runBlocking {
        alerts.failCreate = true
        forward()

        val outcome = handler.onResult(confirmed())

        assertEquals(RobotFallOutcome.Notified(alertSaved = false, smsSent = 2, smsFailed = 0, noSmsPermission = false), outcome)
    }

    @Test
    fun `문자 권한이 없으면 앱 알림만 보내고 알려준다`() = runBlocking {
        sms.permitted = false
        forward()

        val outcome = handler.onResult(confirmed())

        assertEquals(RobotFallOutcome.Notified(alertSaved = true, smsSent = 0, smsFailed = 2, noSmsPermission = true, alertId = "a1"), outcome)
    }

    @Test
    fun `사진이 깨졌거나 너무 크면 사진 없이 알린다`() = runBlocking {
        assertNull(RobotFallHandler.decodePhoto("!!! 깨진 값"))
        assertNull(RobotFallHandler.decodePhoto(""))
        val big = Base64.getEncoder().encodeToString(ByteArray(AlertPhoto.MAX_BYTES + 1))
        assertNull(RobotFallHandler.decodePhoto(big))

        forward()
        handler.onResult(confirmed(photo = "!!!"))
        assertNull(alerts.created.single().second.photo)
    }

    @Test
    fun `보호자 목록을 한 번 못 읽으면 다시 읽어서 문자를 보낸다 (#216)`() = runTest {
        guardianFailures = 1
        forward()

        val outcome = handler.onResult(confirmed())

        assertEquals(2, guardianLoads)
        assertEquals(RobotFallOutcome.Notified(alertSaved = true, smsSent = 2, smsFailed = 0, noSmsPermission = false, alertId = "a1"), outcome)
    }

    @Test
    fun `다시 읽어도 보호자 목록을 못 읽으면 0명으로 감추지 않고 알려준다 (#216)`() = runTest {
        guardianFailures = 5
        forward()

        val outcome = handler.onResult(confirmed()) as RobotFallOutcome.Notified

        assertEquals(2, guardianLoads) // 처음 + 한 번 더
        assertTrue(outcome.guardiansLoadFailed)
        assertEquals(0, outcome.smsSent)
        assertTrue(outcome.alertSaved) // 앱 알림은 따로 간다
        assertTrue(sms.sent.isEmpty())
    }

    // ── #257: 판단 못 함 · 인터넷 없음 · 시험 · 중복 ──

    private fun unjudged(ts: Long? = fallTs) =
        FallResult(false, "카메라로 판단하지 못했어요", ts = ts, impactG = 3.2f, checked = false)

    @Test
    fun `로봇카가 판단하지 못했으면 워치 낙상은 확인 못 한 낙상 의심으로 알린다 (#257)`() = runTest {
        forward()

        val outcome = handler.onResult(unjudged()) as RobotFallOutcome.Notified

        assertFalse(outcome.confirmed)
        assertEquals(2, outcome.smsSent)
        val alert = alerts.created.single().second
        assertEquals(AlertSource.UNCHECKED, alert.source)
        assertNull(alert.photo)
        val text = sms.sent.first().second
        assertTrue(text.startsWith(SmsTemplate.UNCHECKED_HEADER))
        assertTrue(text.contains(SmsTemplate.UNJUDGED_BY))
        assertFalse(text.contains("- 움직임"))
    }

    @Test
    fun `판단하지 못했어도 보러 오기와 시험 버튼은 알리지 않는다 (#257)`() = runTest {
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs, 3.2f, CarProtocol.SOURCE_CHECK))
        assertEquals(RobotFallOutcome.NotChecked, handler.onResult(unjudged()))
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs + 1, 3.2f, CarProtocol.SOURCE_PHONE_TEST))
        assertEquals(RobotFallOutcome.NotChecked, handler.onResult(unjudged(fallTs + 1)))
        assertTrue(alerts.created.isEmpty())
        assertTrue(sms.sent.isEmpty())
    }

    @Test
    fun `알림 저장이 끝나지 않아도 문자는 먼저 보낸다 (#257 인터넷 없음)`() = runTest {
        alerts.hangCreate = true
        forward()

        val outcome = handler.onResult(confirmed()) as RobotFallOutcome.Notified

        assertEquals(2, outcome.smsSent)
        assertFalse(outcome.alertSaved)
        assertNull(outcome.alertId)
        assertEquals(RobotFallHandler.ALERT_SAVE_TIMEOUT_MS, currentTime) // 저장은 시간 제한까지만 기다린다
    }

    @Test
    fun `보호자 목록 읽기가 끝나지 않으면 시간 제한 뒤 못 읽었다고 한다 (#257)`() = runTest {
        val hanging = RobotFallHandler(
            currentUid = { "patient" },
            loadGuardians = { kotlinx.coroutines.awaitCancellation() },
            alertRepo = alerts,
            sms = sms,
            settings = settings,
            clock = { now },
        )
        hanging.onFallForwarded(CarProtocol.fallSuspected(fallTs, 3.2f, "sensor"))

        val outcome = hanging.onResult(confirmed()) as RobotFallOutcome.Notified

        assertTrue(outcome.guardiansLoadFailed)
        assertTrue(outcome.alertSaved)
    }

    @Test
    fun `시험 버튼 낙상이 확정되면 테스트 알림과 테스트 문자로 보낸다 (#257)`() = runTest {
        handler.onFallForwarded(CarProtocol.fallSuspected(fallTs, 3.2f, CarProtocol.SOURCE_PHONE_TEST))

        val outcome = handler.onResult(confirmed()) as RobotFallOutcome.Notified

        assertTrue(outcome.test)
        assertEquals(AlertSource.TEST, alerts.created.single().second.source)
        assertTrue(sms.sent.first().second.startsWith(SmsTemplate.TEST_HEADER))
    }

    @Test
    fun `확인 못 한 낙상 의심은 5분 안에 또 오면 다시 알리지 않는다 (#257)`() = runTest {
        val first = handler.onNotDelivered(com.watchout.gesture.FallSuspected(fallTs, 3.2f, "sensor"))
        now += 30_000 // 갤럭시 낙상이 30초 뒤에 온다
        val second = handler.onNotDelivered(com.watchout.gesture.FallSuspected(fallTs + 30_000, 0f, "samsung"))
        now += RobotFallHandler.UNCHECKED_REPEAT_MILLIS
        val third = handler.onNotDelivered(com.watchout.gesture.FallSuspected(fallTs + 999_000, 3.0f, "sensor"))

        assertTrue(first is RobotFallOutcome.Notified)
        assertEquals(RobotFallOutcome.AlreadyNotified, second)
        assertTrue(third is RobotFallOutcome.Notified)
        assertEquals(2, alerts.created.size)
    }
}
