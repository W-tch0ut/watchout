// FallCoordinator 테스트 (#215): 워치 낙상 흐름의 판단을 사건 순서대로 시험한다.
// 카운트다운·취소·손목 돌리기·보러 오기 쉬는 시간·갤럭시 감지 겹침·폰에 못 보냄·로봇카에 전달 안 됨·결과 화면.
package com.watchout.gesture

import com.watchout.gesture.FallCoordinator.Effect
import com.watchout.gesture.FallCoordinator.Phase
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class FallCoordinatorTest {
    /** 메시지 ts용 벽시계. 기기 시간(nowMs)과 일부러 다르게 둔다 */
    private var epoch = 1_796_000_000_000L
    private val c = FallCoordinator(epochNow = { epoch })

    private fun sends(effects: List<Effect>) = effects.filterIsInstance<Effect.Send>()

    /** 카운트다운을 [fromMs]부터 [toMs]까지 250ms마다 흘려보낸다 (워치처럼). 나온 일을 모두 돌려준다 */
    private fun runTicks(fromMs: Long, toMs: Long): List<Effect> {
        val out = mutableListOf<Effect>()
        var t = fromMs
        while (t <= toMs) {
            out += c.tick(t)
            t += FallCoordinator.TICK_MS
        }
        return out
    }

    private val jolt = JoltDetector.Jolt(2.4f, JoltDetector.Reason.STILL)

    // ── "괜찮으세요?" ──

    @Test
    fun `낙상 의심이면 묻고, 10초 뒤 한 번만 보낸다`() {
        val start = c.onFallSuspected(0, 3.1f, CarProtocol.SOURCE_SENSOR)
        assertTrue(Effect.StartAsking in start)
        assertEquals(Phase.ASKING, c.screen?.phase)
        assertEquals(10, c.screen?.secondsLeft)
        assertTrue(c.asking && c.busy)
        assertEquals(FallCoordinator.TICK_MS, c.msUntilTick(0))

        assertTrue(sends(runTicks(0, 9_999)).isEmpty())
        val sent = sends(runTicks(10_000, 20_000))
        assertEquals(1, sent.size, "보내기는 한 번만")
        assertEquals(CarProtocol.SOURCE_SENSOR, sent[0].source)
        assertEquals(3.1f, sent[0].impactG)
        assertEquals(epoch, sent[0].ts, "메시지 ts는 벽시계")
        assertEquals(Phase.SENDING, c.screen?.phase)
        assertFalse(c.asking)
    }

    @Test
    fun `카운트다운은 남은 초를 보여 주고, 시작 경고 동안은 진동하지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        assertEquals(emptyList<Effect>(), c.tick(500)) // 10초 남음
        assertEquals(emptyList<Effect>(), c.tick(1_500), "9초 표시는 시작 경고(2.1초) 중이라 울리지 않는다") // 9초 남음
        assertEquals(9, c.screen?.secondsLeft)
    }

    @Test
    fun `카운트다운 진동은 6초·3초에 한 번씩만 (250ms 틱마다 울리지 않음)`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val buzzTimes = mutableListOf<Long>()
        var t = 0L
        while (t < 10_000) {
            if (Effect.CountdownBuzz in c.tick(t)) buzzTimes += t
            t += FallCoordinator.TICK_MS
        }
        // 남은 초는 올림이라 6초 표시는 4초 지남부터, 3초 표시는 7초 지남부터. 9초 표시(1~2초)는 시작 경고 중
        assertEquals(listOf(4_000L, 7_000L), buzzTimes)
        assertEquals(2_100L, FallCoordinator.START_BUZZ_MS)
    }

    @Test
    fun `다시 물으면 진동 기억도 처음부터`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 5_000) // 6초 진동함
        c.onCancel(5_000)
        c.tick(9_000) // 취소 화면 닫기
        c.onFallSuspected(20_000, 3f, CarProtocol.SOURCE_SENSOR)
        assertTrue(Effect.CountdownBuzz in runTicks(20_000, 24_500), "새 카운트다운의 6초도 울린다")
    }

    @Test
    fun `묻는 중에 또 온 낙상 의심은 무시한다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        assertEquals(emptyList<Effect>(), c.onFallSuspected(5_000, 4f, CarProtocol.SOURCE_TEST_BUTTON))
        val sent = sends(runTicks(5_000, 10_500))
        assertEquals(CarProtocol.SOURCE_SENSOR, sent.single().source, "처음 것의 카운트다운이 그대로")
    }

    @Test
    fun `10초 안에 괜찮아요면 보내지 않고 3초 뒤 닫는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val e = c.onCancel(4_000)
        assertTrue(Effect.StopAsking(stopVibration = true) in e)
        assertTrue(Effect.CancelNotification in e)
        assertEquals(Phase.CANCELLED, c.screen?.phase)
        assertTrue(sends(runTicks(4_000, 20_000)).isEmpty())
        assertNull(c.screen, "3초 뒤 저절로 닫힘")
    }

    @Test
    fun `결과 화면에서 괜찮아요는 화면만 닫는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 10_000)
        c.onSendResult(10_100, epoch, ok = true)
        val e = c.onCancel(11_000)
        assertNull(c.screen)
        assertTrue(Effect.StopAsking(stopVibration = false) in e)
    }

    // ── 손목 두 번 돌리기 ──

    @Test
    fun `손목 두 번 돌리기는 취소하고 조용히 보러 오게 한다`() {
        c.onFallSuspected(0, 3.3f, CarProtocol.SOURCE_SENSOR)
        val e = c.onTwist(3_000)
        assertTrue(Effect.TwistBuzz in e)
        val send = sends(e).single()
        assertEquals(CarProtocol.SOURCE_CHECK, send.source)
        assertEquals(3.3f, send.impactG)
        assertEquals(Phase.CANCELLED, c.screen?.phase)
        assertTrue(sends(runTicks(3_000, 20_000)).isEmpty(), "낙상 의심(sensor)은 보내지 않는다")
    }

    @Test
    fun `묻는 중이 아니면 손목 돌리기는 아무 일도 안 한다`() {
        assertEquals(emptyList<Effect>(), c.onTwist(0))
    }

    @Test
    fun `손목 돌려 부른 뒤 5분 안의 보러 오기는 다시 부르지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        c.onTwist(2_000)
        runTicks(2_000, 6_000) // 취소 화면이 닫힐 때까지
        assertNull(c.screen)
        assertTrue(sends(c.onJolt(60_000, jolt)).isEmpty())
        assertEquals(1, sends(c.onJolt(2_000 + FallCoordinator.LOOK_SAME_EVENT_MS, jolt)).size)
    }

    // ── 보러 오기·갤럭시 ──

    @Test
    fun `보러 오기는 묻지 않고 check로 보내고, 낙상 화면이 떠 있으면 그쪽이 맡는다`() {
        val e = c.onJolt(0, jolt)
        assertEquals(CarProtocol.SOURCE_CHECK, sends(e).single().source)
        assertNull(c.screen, "화면은 띄우지 않는다")

        val other = FallCoordinator(epochNow = { epoch })
        other.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        assertEquals(emptyList<Effect>(), other.onJolt(1_000, jolt))
    }

    @Test
    fun `갤럭시 감지 즉시 보러 오기는 1분 안의 보러 오기와 같은 넘어짐으로 본다`() {
        c.onJolt(0, jolt)
        assertTrue(sends(c.onSamsungCheck(30_000)).isEmpty())
        assertEquals(1, sends(c.onSamsungCheck(61_000)).size)
    }

    @Test
    fun `보러 오는 중에 온 갤럭시 응답 없음은 바로 보낸다`() {
        c.onSamsungCheck(0)
        val e = c.onSamsungFall(30_000)
        assertEquals(CarProtocol.SOURCE_SAMSUNG, sends(e).single().source)
        assertEquals(Phase.SENDING, c.screen?.phase)
        val ok = c.onSendResult(30_100, epoch, ok = true)
        assertEquals(Phase.SENT, c.screen?.phase)
        assertTrue(c.screen!!.message.startsWith("갤럭시 낙상 감지"))
        assertTrue(ok.any { it is Effect.Notify })
    }

    @Test
    fun `묻는 중·보내는 중·확인 중·확정이면 갤럭시 응답 없음을 건너뛴다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        assertTrue(sends(c.onSamsungFall(1_000)).isEmpty()) // 묻는 중
        runTicks(1_000, 10_000)
        assertTrue(sends(c.onSamsungFall(10_100)).isEmpty()) // 보내는 중
        c.onSendResult(10_200, epoch, ok = true)
        assertTrue(sends(c.onSamsungFall(10_300)).isEmpty()) // 확인 중
        c.onResult(20_000, """{"confirmed":true,"msg":"보호자에게 알렸어요"}""")
        assertTrue(sends(c.onSamsungFall(20_100)).isEmpty()) // 확정
    }

    @Test
    fun `진행 중(묻기·보내기·확인하러 가는 중)일 때만 바쁘다`() {
        assertFalse(c.busy)
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        assertTrue(c.busy) // 묻는 중
        val ts = sends(runTicks(0, 10_000)).single().ts
        assertTrue(c.busy) // 보내는 중
        c.onSendResult(10_100, ts, ok = true)
        assertTrue(c.busy) // 확인하러 가는 중
        c.onResult(20_000, """{"confirmed":true,"msg":"보호자에게 알렸어요"}""")
        assertFalse(c.busy, "알렸어요 화면은 막지 않는다")
    }

    @Test
    fun `폰에 못 보냈어요 화면이 떠 있어도 보러 오기와 갤럭시 즉시 보러 오기는 부른다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        c.onSendResult(13_000, ts, ok = false)
        assertEquals(Phase.FAILED, c.screen?.phase)
        assertFalse(c.busy)
        // 사용자가 쓰러져 화면을 닫지 못해도 몇 시간 뒤 보러 오기는 간다
        assertEquals(CarProtocol.SOURCE_CHECK, sends(c.onJolt(3 * 60 * 60 * 1000L, jolt)).single().source)
        val d = FallCoordinator(epochNow = { epoch })
        d.onResult(0, """{"confirmed":true,"msg":"알렸어요"}""")
        assertEquals(1, sends(d.onSamsungCheck(1_000)).size)
    }

    // ── 폰에 못 보냄 ──

    @Test
    fun `폰에 못 보내면 확인하러 가는 중 대신 실패를 보이고 닫지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        val e = c.onSendResult(14_000, ts, ok = false)
        assertEquals(Phase.FAILED, c.screen?.phase)
        assertTrue(c.screen!!.message.startsWith("폰에 못 보냈어요"))
        assertTrue(Effect.WakeScreen in e && Effect.FailBuzz in e)
        assertTrue(e.any { it is Effect.Notify })
        assertNull(c.msUntilTick(14_000), "저절로 닫지 않는다")
        runTicks(14_000, 14_000 + FallCoordinator.SENT_TIMEOUT_MS)
        assertEquals(Phase.FAILED, c.screen?.phase)
    }

    @Test
    fun `보내는 중 화면을 닫았어도 실패는 알린다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        c.onCancel(10_500)
        assertNull(c.screen)
        c.onSendResult(13_000, ts, ok = false)
        assertEquals(Phase.FAILED, c.screen?.phase)
    }

    @Test
    fun `보러 오기를 못 보내면 기록만 하고 다음 보러 오기는 막지 않는다`() {
        val ts = sends(c.onJolt(0, jolt)).single().ts
        val e = c.onSendResult(3_000, ts, ok = false)
        assertNull(c.screen)
        assertTrue(e.single() is Effect.Log)
        assertEquals(1, sends(c.onJolt(10_000, jolt)).size)
    }

    @Test
    fun `보낸 뒤 결과가 3분 안 오면 화면을 닫는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 10_000)
        c.onSendResult(10_100, epoch, ok = true)
        assertEquals(FallCoordinator.SENT_TIMEOUT_MS, c.msUntilTick(10_100))
        val e = c.tick(10_100 + FallCoordinator.SENT_TIMEOUT_MS)
        assertNull(c.screen)
        assertTrue(Effect.CancelNotification in e)
    }

    // ── 로봇카 결과 ──

    @Test
    fun `낙상 아님은 30초 보여 주고 닫고, 확정은 둔다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 10_000)
        c.onSendResult(10_100, epoch, ok = true)
        c.onResult(40_000, """{"confirmed":false,"msg":"서 계셨어요"}""")
        assertEquals(Phase.NOT_CONFIRMED, c.screen?.phase)
        c.tick(40_000 + FallCoordinator.RESULT_CLOSE_MS)
        assertNull(c.screen)

        val d = FallCoordinator(epochNow = { epoch })
        val e = d.onResult(0, """{"confirmed":true,"msg":"보호자에게 알렸어요"}""")
        assertEquals(Phase.CONFIRMED, d.screen?.phase)
        assertTrue(Effect.WakeScreen in e)
        assertNull(d.msUntilTick(0))
    }

    @Test
    fun `보러 온 결과가 괜찮음이면 화면 없이 기록만`() {
        c.onJolt(0, jolt)
        val e = c.onResult(60_000, """{"confirmed":false,"msg":""}""")
        assertNull(c.screen)
        assertEquals(listOf(Effect.Log("🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요")), e)
    }

    @Test
    fun `보러 온 결과가 쓰러짐이면 확정 화면`() {
        c.onJolt(0, jolt)
        c.onResult(60_000, """{"confirmed":true,"msg":"보호자에게 알렸어요"}""")
        assertEquals(Phase.CONFIRMED, c.screen?.phase)
    }

    @Test
    fun `묻는 중에 온 지난 결과는 묻는 화면을 덮지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        c.onResult(2_000, """{"confirmed":false,"msg":"x"}""")
        assertEquals(Phase.ASKING, c.screen?.phase)
        assertEquals(1, sends(runTicks(2_000, 10_000)).size)
    }

    // ── 폰이 로봇카에 전달 못 함 (delivered:false) ──

    @Test
    fun `전달 안 됨은 낙상 아님이 아니라 실패로 보인다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        c.onSendResult(10_100, ts, ok = true)
        val msg = "로봇카에 연결되지 않아 확인하러 못 가요"
        val e = c.onResult(10_500, """{"confirmed":false,"delivered":false,"msg":"$msg","ts":$ts,"impact_g":3.0}""")
        assertEquals(Phase.FAILED, c.screen?.phase)
        assertEquals(msg, c.screen?.message)
        assertTrue(Effect.WakeScreen in e)
        assertNull(c.msUntilTick(10_500))
    }

    @Test
    fun `보내기 성공보다 전달 안 됨이 먼저 와도 실패가 남는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        c.onResult(10_050, """{"confirmed":false,"delivered":false,"msg":"m","ts":$ts}""")
        c.onSendResult(10_100, ts, ok = true)
        assertEquals(Phase.FAILED, c.screen?.phase)
    }

    @Test
    fun `보러 오기가 전달 안 됨이면 기록만 한다`() {
        val ts = sends(c.onJolt(0, jolt)).single().ts
        val e = c.onResult(1_000, """{"confirmed":false,"delivered":false,"msg":"로봇카 연결 안 됨","ts":$ts}""")
        assertNull(c.screen)
        assertEquals(listOf(Effect.Log("⚠ 보러 오기: 로봇카 연결 안 됨")), e)
    }

    @Test
    fun `모르는 ts의 전달 안 됨은 지금 화면을 덮지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val ts = sends(runTicks(0, 10_000)).single().ts
        c.onSendResult(10_100, ts, ok = true)
        c.onResult(10_200, """{"confirmed":false,"delivered":false,"msg":"m","ts":${ts - 99_999}}""")
        assertEquals(Phase.SENT, c.screen?.phase)
    }

    @Test
    fun `결과 읽기는 delivered가 없으면 전달된 것으로 본다`() {
        assertEquals(true, FallCoordinator.parseResult("""{"confirmed":false,"msg":"m"}""")?.delivered)
        assertEquals(false, FallCoordinator.parseResult("""{"confirmed":false,"delivered":false,"msg":"m","ts":5}""")?.delivered)
        assertEquals(5L, FallCoordinator.parseResult("""{"confirmed":false,"delivered":false,"msg":"m","ts":5}""")?.ts)
        assertNull(FallCoordinator.parseResult("깨진 글자"))
    }

    // ── 끝낼 때 ──

    @Test
    fun `감지를 끄면 묻던 것은 보내지 않고 정리한다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        val e = c.release()
        assertNull(c.screen)
        assertTrue(Effect.CancelNotification in e)
        assertTrue(sends(runTicks(0, 20_000)).isEmpty())
    }

    @Test
    fun `서비스는 둔 채 낙상 감지만 끄면 묻던 것을 보내지 않는다`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 4_000)
        val e = c.onDetectionOff()
        assertNull(c.screen)
        assertTrue(Effect.StopAsking(stopVibration = true) in e)
        assertTrue(sends(runTicks(4_250, 20_000)).isEmpty())
    }

    @Test
    fun `낙상 감지만 꺼도 확인 중 화면과 저절로 닫기는 그대로`() {
        c.onFallSuspected(0, 3f, CarProtocol.SOURCE_SENSOR)
        runTicks(0, 10_000)
        c.onSendResult(10_100, epoch, ok = true)
        assertEquals(emptyList<Effect>(), c.onDetectionOff())
        assertEquals(Phase.SENT, c.screen?.phase)
        assertEquals(FallCoordinator.SENT_TIMEOUT_MS, c.msUntilTick(10_100))
    }

    @Test
    fun `감지를 꺼도 결과 화면은 그대로 둔다`() {
        c.onResult(0, """{"confirmed":true,"msg":"알렸어요"}""")
        assertEquals(emptyList<Effect>(), c.release())
        assertEquals(Phase.CONFIRMED, c.screen?.phase)
    }
}
