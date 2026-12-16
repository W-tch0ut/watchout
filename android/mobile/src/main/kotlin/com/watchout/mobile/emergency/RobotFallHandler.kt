// 로봇카의 낙상 확인 결과를 받아 보호자에게 알리는 두뇌 (#45·#78).
// IgnoreReason(결과를 무시한 이유), RobotFallOutcome(처리 결과), RobotFallHandler(맞는 결과만 받기 → 앱 알림 → 문자).
// 119는 실제로 연락하지 않는다 (시뮬레이션).
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallResult
import com.watchout.gesture.FallSuspected
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.mobile.alert.AlertPhoto
import com.watchout.mobile.alert.AlertRepository
import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.alert.NewAlert
import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.sms.SmsSender
import com.watchout.mobile.sms.SmsSettingsStore
import com.watchout.mobile.sms.SmsTemplate
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.util.Base64

// ── 결과 종류 ──

/** 로봇카 결과를 무시한 이유 */
enum class IgnoreReason(val message: String) {
    /** 폰이 낙상 의심을 보낸 적이 없다 (같은 Wi-Fi의 다른 기기가 보낸 가짜일 수 있다) */
    NOT_REQUESTED("요청하지 않은 낙상 결과라 무시했어요"),

    /** 낙상 의심과 시각(ts)이 다르다 */
    TS_MISMATCH("다른 낙상의 결과라 무시했어요"),

    /** 너무 늦게 왔다 */
    STALE("너무 늦게 온 결과라 무시했어요"),
}

/** 로봇카 결과를 처리한 뒤 일어난 일. 화면 알림·기록에 쓴다 */
sealed interface RobotFallOutcome {
    data class Ignored(val reason: IgnoreReason) : RobotFallOutcome

    /** 로봇카가 쓰러진 모습을 보지 못했다 → 아무에게도 알리지 않는다 */
    data object NotConfirmed : RobotFallOutcome

    /**
     * 로봇카가 카메라로 판단하지 못했는데(`checked:false`, #257) 보호자에게 알릴 낙상 의심이 아니다
     * (보러 오기·시험 버튼). 알리지 않는다
     */
    data object NotChecked : RobotFallOutcome

    /** 확인 못 한 낙상 의심을 조금 전([RobotFallHandler.UNCHECKED_REPEAT_MILLIS] 안)에 이미 알렸다 → 또 보내지 않는다 (#257) */
    data object AlreadyNotified : RobotFallOutcome

    /** 로그인하지 않아서 보호자 목록을 읽을 수 없다 */
    data object NotSignedIn : RobotFallOutcome

    /**
     * 알림을 보냈다. 119는 항상 시뮬레이션이라 따로 담지 않는다.
     * @property alertSaved 보호자 앱 알림 저장 성공
     * @property smsSent 문자를 보낸 보호자 수
     * @property smsFailed 문자를 못 보낸 보호자 수 (권한 없음 포함)
     * @property noSmsPermission 문자 권한이 없음
     * @property guardiansLoadFailed 보호자 목록을 (한 번 더 해 봐도) 읽지 못해 문자를 아무에게도 못 보냈다 (#216).
     *   "보호자 0명"과 다르다: 화면·알림에 "보호자 목록을 못 읽었어요"로 따로 알린다
     * @property alertId 저장한 보호자 알림 id. 저장하지 못했으면 null (출동 영상 토큰에 쓴다, #200)
     * @property confirmed 로봇카가 쓰러짐을 확정했나. false면 "확인 못 한 낙상 의심"으로 알렸다 (#224·#257).
     *   출동 영상 토큰은 확정일 때만 넘긴다
     * @property test 시험 버튼으로 시작한 낙상이라 [테스트]로 알렸다 (#257)
     */
    data class Notified(
        val alertSaved: Boolean,
        val smsSent: Int,
        val smsFailed: Int,
        val noSmsPermission: Boolean,
        val guardiansLoadFailed: Boolean = false,
        val alertId: String? = null,
        val confirmed: Boolean = true,
        val test: Boolean = false,
    ) : RobotFallOutcome
}

// ── 처리 ──

/**
 * 로봇카의 낙상 확인 결과를 받아 보호자에게 알리는 "두뇌" (#78).
 *
 * 흐름: 워치 충격 + 10초 무응답(워치에서 취소 가능) 또는 갤럭시 워치 낙상 감지 + 30초 무응답(#45)
 *      → 폰이 로봇카에 낙상 의심 전달([onFallForwarded])
 *      → 로봇카가 다가가 카메라로 확인 → 결과 수신([onResult])
 *      → 확정이면 ① 보호자 번호로 문자 ② 보호자 앱 알림(사진·움직임) ③ 119 시뮬레이션(화면만)
 *      → 로봇카가 판단하지 못했으면(`checked:false`, #257) 로봇카가 못 간 것(#224)처럼 "확인 못 한 낙상 의심"
 *
 * 안전장치
 * - 폰이 **직접 보낸 낙상 의심**과 시각이 같고, [MAX_WAIT_MILLIS] 안에 온 결과만 받는다.
 *   로봇카 MQTT는 같은 Wi-Fi 누구나 쓸 수 있어서, 가짜 "쓰러짐 확인"으로 진짜 문자가 나가는 걸 막는다.
 * - 보낸 낙상 의심을 **시각(ts)마다 따로** 기억한다(최대 [MAX_PENDING]개). 로봇카가 "보러 오기"를 확인하는 중에
 *   진짜 낙상 의심을 또 보내도, 먼저 보낸 것의 결과를 "다른 낙상"으로 버리지 않는다 (전에는 새 것으로 덮어썼다).
 * - 로봇카는 확인 중에 온 낙상 의심을 버린다(지금 확인이 같은 사람을 보므로, #181). 그래서 결과 하나를 처리하면
 *   그 낙상 의심과 **그 뒤에 보낸 것들**을 같이 잊는다. 같은 결과가 두 번 와도(QoS 1 재전송) 한 번만 알린다.
 * - 문자는 인터넷 없이 유심으로 갈 수 있으니 알림 저장을 기다리지 않는다 (#257). Firestore 쓰기는 인터넷이 없으면
 *   실패하지 않고 서버가 받을 때까지 기다리므로, 저장·목록 읽기에 시간 제한을 둔다(저장은 인터넷이 돌아오면 이어서 됨).
 * - 확인 못 한 낙상 의심은 [UNCHECKED_REPEAT_MILLIS] 안에 또 오면 다시 알리지 않는다 (같은 낙상의 sensor + samsung, #257).
 * - 시험 버튼(test_button·phone_test)으로 시작한 낙상은 확정돼도 [테스트]로 알린다 (#257).
 * - 안드로이드 기능에 기대지 않아서 PC에서 테스트할 수 있다. 번호·문자 내용은 로그에 남기지 않는다.
 *
 * @param currentUid 로그인한 환자 uid. 로그아웃 상태면 null
 * @param loadGuardians 환자의 보호자 연락처 목록 (Firestore)
 * @param clock 지금 시각 (테스트에서 바꿔 끼운다)
 */
class RobotFallHandler(
    private val currentUid: () -> String?,
    private val loadGuardians: suspend (uid: String) -> List<Guardian>,
    private val alertRepo: AlertRepository,
    private val sms: SmsSender,
    private val settings: SmsSettingsStore,
    private val clock: () -> Long = System::currentTimeMillis,
    private val zone: ZoneId = ZoneId.systemDefault(),
) {
    /** 결과를 기다리는 낙상 의심 하나와 보낸 시각 */
    private class Pending(val suspected: FallSuspected, val sentAt: Long)

    private val lock = Any()

    /** 시각(ts) → 결과를 기다리는 낙상 의심. 보낸 순서대로 */
    private val pending = LinkedHashMap<Long, Pending>()

    /** 마지막으로 "확인 못 한 낙상 의심"을 알린 시각 (없으면 null) */
    private var lastUncheckedAt: Long? = null

    /** 폰이 로봇카로 낙상 의심을 보냈다. 이 값과 맞는 결과만 나중에 받는다. */
    fun onFallForwarded(json: String) {
        val suspected = CarProtocol.parseFallSuspected(json) ?: return
        synchronized(lock) {
            pending.remove(suspected.ts) // 같은 시각을 다시 보내면 새로 센다
            pending[suspected.ts] = Pending(suspected, clock())
            while (pending.size > MAX_PENDING) pending.remove(pending.keys.first())
        }
    }

    /**
     * 환자가 🆘 낙상 화면에서 [상황 종료]·[직접 신고]를 눌렀다 (#275): 기다리던 낙상 의심을 모두 잊는다.
     * 그 뒤 로봇카 결과가 와도 "보내지 않은 결과"로 버려져 보호자에게 알리지 않는다 (워치 [괜찮아요]와 같은 뜻).
     * @return 잊은 개수
     */
    fun cancelPending(): Int = synchronized(lock) {
        val n = pending.size
        pending.clear()
        n
    }

    /** 시각 [ts]의 낙상 의심이 어디서 왔나 ("sensor", "samsung", "check"…). 기다리는 것이 아니면 null */
    fun pendingSource(ts: Long?): String? = synchronized(lock) { ts?.let { pending[it] }?.suspected?.source }

    /** 로봇카 결과를 처리한다. 확정이면 알림·문자를 보낸다. */
    suspend fun onResult(result: FallResult): RobotFallOutcome {
        // 1) 내가 보낸 낙상 의심과 맞는 결과인가? 맞으면 그것만 잊는다(한 번만 처리)
        val suspected: FallSuspected = synchronized(lock) {
            if (pending.isEmpty()) return RobotFallOutcome.Ignored(IgnoreReason.NOT_REQUESTED)
            val ts = result.ts
            val p = ts?.let { pending.remove(it) } ?: return RobotFallOutcome.Ignored(IgnoreReason.TS_MISMATCH)
            // 이 확인 중에 보낸 뒤 낙상 의심은 로봇카가 버린다 (지금 확인이 같은 사람을 보므로, 2026-12-08 팀 결정 #181).
            // 이 결과로 같이 확인된 것으로 보고 잊는다
            pending.keys.removeAll { it > ts }
            val now = clock()
            pending.values.removeAll { now - it.sentAt > MAX_WAIT_MILLIS } // 오래된 것도 같이 정리
            if (now - p.sentAt > MAX_WAIT_MILLIS) return RobotFallOutcome.Ignored(IgnoreReason.STALE)
            p.suspected
        }
        // 2) 로봇카가 카메라로 판단하지 못했다 (#257): "아님"이 아니라 "모름" → 진짜 낙상 의심이면 #224처럼 알린다
        if (!result.checked) {
            if (!shouldNotifyUnchecked(suspected.source)) return RobotFallOutcome.NotChecked
            return notifyUncheckedOnce(suspected, SmsTemplate.UNJUDGED_BY)
        }
        // 3) 로봇카가 쓰러진 모습을 보지 못했다 → 알리지 않는다 (사진도 보내지 않는다)
        if (!result.confirmed) return RobotFallOutcome.NotConfirmed

        val uid = currentUid() ?: return RobotFallOutcome.NotSignedIn
        val test = isTestSource(suspected.source)
        return notifyGuardians(
            uid = uid,
            suspected = suspected,
            alert = NewAlert(
                moving = result.moving ?: false,
                source = if (test) AlertSource.TEST else AlertSource.ROBOT,
                photo = decodePhoto(result.photoB64),
            ),
            moving = result.moving,
            confirmed = true,
            test = test,
        )
    }

    /**
     * 로봇카로 보내지 못한 낙상 의심을 보호자에게 알린다 (#224, 2026-12-09 사용자 결정).
     * 로봇카가 꺼져 있거나 연결이 끊겨 카메라로 확인할 수 없으니, 쓰러짐 "확인"이 아니라 "낙상 의심(확인 못 함)"으로 알린다.
     * 앱 알림은 [AlertSource.UNCHECKED](사진·움직임 없음), 문자 머리말은 [SmsTemplate.UNCHECKED_HEADER].
     * 알릴 낙상 의심인지([shouldNotifyUnchecked])는 부르는 쪽([FallRouter])이 정한다.
     */
    suspend fun onNotDelivered(suspected: FallSuspected): RobotFallOutcome {
        synchronized(lock) { pending.remove(suspected.ts) } // 결과가 오지 않을 낙상 의심이다
        return notifyUncheckedOnce(suspected, SmsTemplate.UNCHECKED_BY)
    }

    /** "확인 못 한 낙상 의심"을 알린다. 조금 전에 알렸으면 다시 보내지 않는다 (같은 낙상의 sensor + samsung, #257) */
    private suspend fun notifyUncheckedOnce(suspected: FallSuspected, why: String): RobotFallOutcome {
        val uid = currentUid() ?: return RobotFallOutcome.NotSignedIn
        synchronized(lock) {
            val now = clock()
            val last = lastUncheckedAt
            if (last != null && now - last in 0 until UNCHECKED_REPEAT_MILLIS) return RobotFallOutcome.AlreadyNotified
            lastUncheckedAt = now
        }
        return notifyGuardians(
            uid = uid,
            suspected = suspected,
            alert = NewAlert(moving = false, source = AlertSource.UNCHECKED, photo = null),
            moving = null,
            confirmed = false,
            uncheckedBy = why,
        )
    }

    /**
     * ① 보호자 번호로 문자 ② 보호자 앱 알림. 119는 시뮬레이션.
     * 문자는 인터넷 없이도 유심으로 갈 수 있으니 알림 저장을 기다리지 않는다 (#257): 저장은 같이 시작해 두고
     * [ALERT_SAVE_TIMEOUT_MS]까지만 기다린다. 못 기다린 저장도 취소되지 않고 인터넷이 돌아오면 서버로 간다.
     */
    private suspend fun notifyGuardians(
        uid: String,
        suspected: FallSuspected,
        alert: NewAlert,
        moving: Boolean?,
        confirmed: Boolean,
        test: Boolean = false,
        uncheckedBy: String = SmsTemplate.UNCHECKED_BY,
    ): RobotFallOutcome.Notified = coroutineScope {
        // 보호자 앱 알림 저장은 같이 시작한다 (사진은 쓰러짐이 확정됐을 때만)
        val saving = async {
            try {
                withTimeoutOrNull(ALERT_SAVE_TIMEOUT_MS) { alertRepo.create(uid, alert) }
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                null
            }
        }

        // 보호자 번호로 문자. 목록을 못 읽으면 한 번 더 해 본다. 그래도 안 되면 "0명"으로 감추지 않고 따로 알린다 (#216)
        val guardians = loadGuardiansWithRetry(uid)
        val header = when {
            test -> SmsTemplate.TEST_HEADER
            confirmed -> SmsTemplate.CONFIRMED_HEADER
            else -> SmsTemplate.UNCHECKED_HEADER
        }
        val text = SmsTemplate.compose(
            s = settings.load(),
            time = LocalDateTime.ofInstant(Instant.ofEpochMilli(suspected.ts), zone),
            impactG = suspected.impactG,
            confirmedBy = if (confirmed) "로봇카 카메라로 쓰러짐 확인" else uncheckedBy,
            moving = moving,
            // 갤럭시 워치 기본 낙상 감지로 시작됐으면 충격값 대신 그렇게 적는다 (#45)
            trigger = when (suspected.source) {
                SamsungFallWatcher.SOURCE -> SmsTemplate.SAMSUNG_TRIGGER
                CarProtocol.SOURCE_CHECK -> SmsTemplate.CHECK_TRIGGER // "쿵!" 보러 와서 확인 (#45)
                else -> null
            },
            header = header,
        )
        val noPermission = !sms.canSend()
        var sent = 0
        guardians.orEmpty().forEach { if (trySms(it.phone, text)) sent++ }

        val alertId = saving.await()
        RobotFallOutcome.Notified(
            alertSaved = alertId != null,
            smsSent = sent,
            smsFailed = guardians.orEmpty().size - sent,
            noSmsPermission = noPermission,
            guardiansLoadFailed = guardians == null,
            alertId = alertId,
            confirmed = confirmed,
            test = test,
        )
    }

    // ── 내부 도움 함수 ──

    /** 보호자 목록. 못 읽으면 [GUARDIAN_RETRY_MS] 쉬고 한 번 더, 그래도 못 읽으면 null */
    private suspend fun loadGuardiansWithRetry(uid: String): List<Guardian>? {
        repeat(GUARDIAN_TRIES) { attempt ->
            try {
                // 인터넷이 없고 폰에 받아 둔 목록도 없으면 끝없이 기다릴 수 있다 → 시간 제한 (#257).
                // withTimeout의 예외는 취소 예외라 아래에서 다시 던져지므로, 못 기다리면 null로 받아 실패로 센다
                withTimeoutOrNull(GUARDIAN_LOAD_TIMEOUT_MS) { loadGuardians(uid) }?.let { return it }
                if (attempt < GUARDIAN_TRIES - 1) delay(GUARDIAN_RETRY_MS)
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                if (attempt < GUARDIAN_TRIES - 1) delay(GUARDIAN_RETRY_MS)
            }
        }
        return null
    }

    private fun trySms(phone: String, text: String): Boolean {
        if (!sms.canSend()) return false
        return try {
            sms.send(phone, text)
            true
        } catch (e: Exception) {
            false
        }
    }

    companion object {
        /** 낙상 의심을 보낸 뒤 결과를 기다리는 최대 시간 (로봇카가 다가가 확인하는 시간 포함) */
        const val MAX_WAIT_MILLIS = 5 * 60 * 1000L

        /** 한꺼번에 기다리는 낙상 의심 수. 넘으면 가장 오래된 것부터 잊는다 */
        const val MAX_PENDING = 8

        /** 보호자 목록 읽기: 처음 + 한 번 더 (#216) */
        private const val GUARDIAN_TRIES = 2

        /** 다시 읽기 전에 쉬는 시간 (잠깐 끊긴 인터넷이 돌아오게) */
        const val GUARDIAN_RETRY_MS = 1_000L

        /** 보호자 목록 한 번 읽기를 기다리는 최대 시간 (#257) */
        const val GUARDIAN_LOAD_TIMEOUT_MS = 5_000L

        /** 보호자 앱 알림 저장을 기다리는 최대 시간. 문자는 이것을 기다리지 않는다 (#257) */
        const val ALERT_SAVE_TIMEOUT_MS = 10_000L

        /** 확인 못 한 낙상 의심을 이 안에 또 알리지 않는다 (같은 낙상의 sensor 뒤 samsung 30초 등, #257) */
        const val UNCHECKED_REPEAT_MILLIS = 5 * 60 * 1000L

        /** 우리 워치 충격 감지의 source */
        const val SOURCE_SENSOR = CarProtocol.SOURCE_SENSOR

        /**
         * 로봇카가 확인하지 못했을 때 보호자에게 알릴 낙상 의심인가 (#224·#257): 워치 충격 감지(sensor)와 갤럭시 낙상(samsung)만.
         * 보러 오기(check)는 근거가 약해 묻지도 않았으니 알리지 않고, 시험 버튼(test_button·phone_test)은 진짜 문자를 보내지 않는다.
         */
        fun shouldNotifyUnchecked(source: String?): Boolean =
            source == SOURCE_SENSOR || source == SamsungFallWatcher.SOURCE

        /** 시험 버튼으로 시작한 낙상인가: 확정돼도 [테스트]로 알린다 (#257) */
        fun isTestSource(source: String?): Boolean =
            source == CarProtocol.SOURCE_TEST_BUTTON || source == CarProtocol.SOURCE_PHONE_TEST

        /** Base64 사진을 JPEG으로. 깨졌거나 너무 크면 null (사진 없이 알린다) */
        fun decodePhoto(b64: String?): AlertPhoto? {
            if (b64.isNullOrEmpty()) return null
            val bytes = runCatching { Base64.getDecoder().decode(b64) }.getOrNull() ?: return null
            return AlertPhoto(bytes).takeIf { bytes.isNotEmpty() && bytes.size <= AlertPhoto.MAX_BYTES }
        }
    }
}
