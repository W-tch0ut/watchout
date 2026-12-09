// 보호자 실시간 영상 보기 (#200): 서버 함수 startLiveView/stopLiveView, live/{환자}/frame 듣기, 남은 시간·안내 글.
// LiveFrame·LiveViewApi(약속)·LiveViewException, LiveViewRules(순수 규칙), LiveViewState, LiveViewSession(화면 하나의 두뇌).
package com.watchout.mobile.video

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Base64
import java.util.Locale

/** 차가 보낸 한 장 (JPEG). ByteArray는 ==로 내용을 비교하지 않아서 내용으로 비교하게 감싼다 */
class LiveFrame(val jpeg: ByteArray, val ts: Long) {
    override fun equals(other: Any?): Boolean = other is LiveFrame && ts == other.ts && jpeg.contentEquals(other.jpeg)

    override fun hashCode(): Int = 31 * jpeg.contentHashCode() + ts.hashCode()

    companion object {
        /** `{jpg: Base64, ts}` 칸 값을 읽는다. 없거나 깨졌으면 null */
        fun parse(value: Any?): LiveFrame? {
            val m = value as? Map<*, *> ?: return null
            val b64 = m["jpg"] as? String ?: return null
            val bytes = runCatching { Base64.getDecoder().decode(b64) }.getOrNull() ?: return null
            if (bytes.isEmpty()) return null
            return LiveFrame(bytes, (m["ts"] as? Number)?.toLong() ?: 0L)
        }
    }
}

/** 서버 함수가 거절한 까닭 ([code]는 FirebaseFunctionsException.Code 이름, 모르면 null) */
class LiveViewException(val code: String?) : Exception("live view failed: $code")

/** 실시간 영상에 쓰는 서버 일. 실제는 [FirebaseLiveViewApi], 테스트는 가짜 */
interface LiveViewApi {
    /** startLiveView. 볼 수 있는 끝 시각(until, ms)을 돌려준다. 거절하면 [LiveViewException] */
    suspend fun start(patientUid: String, alertId: String): Long

    /** stopLiveView */
    suspend fun stop(patientUid: String)

    /** live/{환자}/frame. 칸이 비면 null. 읽을 수 없으면 예외로 끝난다 */
    fun frames(patientUid: String): Flow<LiveFrame?>
}

/** 실시간 영상 화면 규칙. 안드로이드에 기대지 않아서 PC에서 테스트한다 */
object LiveViewRules {
    /** 한 장을 받은 뒤 이만큼 새 장이 없으면 "오지 않아요" */
    const val FRAME_GAP_MS = 5_000L

    /** 첫 장을 기다리는 시간. 차가 요청을 1초마다 보고 팔 카메라를 켜는 데 시간이 걸려 첫 장은 넉넉히 기다린다 */
    const val FIRST_FRAME_WAIT_MS = 15_000L

    const val WAITING = "영상 기다리는 중…"
    const val NOT_COMING = "로봇카에서 영상이 오지 않아요"

    /** 남은 시간 "2:05". 지났으면 "0:00" */
    fun remaining(until: Long, now: Long): String {
        val s = ((until - now).coerceAtLeast(0) + 999) / 1000
        return String.format(Locale.ROOT, "%d:%02d", s / 60, s % 60)
    }

    /** 그림 위에 띄울 안내. 잘 오고 있으면 null */
    fun notice(startedAt: Long?, lastFrameAt: Long?, now: Long): String? = when {
        startedAt == null -> null
        lastFrameAt == null -> if (now - startedAt < FIRST_FRAME_WAIT_MS) WAITING else NOT_COMING
        now - lastFrameAt >= FRAME_GAP_MS -> NOT_COMING
        else -> null
    }

    /** 서버 함수가 거절한 까닭 → 읽을 수 있는 글 */
    fun errorMessage(code: String?): String = when (code) {
        "PERMISSION_DENIED" -> "볼 수 없는 알림이에요"
        "FAILED_PRECONDITION" -> "실시간 영상은 쓰러짐 확인 뒤 24시간까지만 볼 수 있어요"
        "UNAUTHENTICATED" -> "로그인이 필요해요"
        else -> "실시간 영상을 켜지 못했어요. 인터넷 연결을 확인해 주세요"
    }
}

/** 실시간 영상 화면 상태 */
data class LiveViewState(
    /** 서버가 허락한 끝 시각. 아직 모르면 null */
    val until: Long? = null,
    /** 서버가 허락한 시각 (첫 장 기다리기 기준) */
    val startedAt: Long? = null,
    val frame: LiveFrame? = null,
    val lastFrameAt: Long? = null,
    val now: Long = 0L,
    val error: String? = null,
    /** 끝났다 (시간이 다 됐거나 [끄기]) → 화면을 닫는다 */
    val closed: Boolean = false,
) {
    val notice: String? get() = if (error != null) null else LiveViewRules.notice(startedAt, lastFrameAt, now)
    val remaining: String? get() = until?.let { LiveViewRules.remaining(it, now) }
}

/**
 * 실시간 영상 화면 하나의 두뇌 (#200). 화면이 열릴 때 만들고 [start], 닫힐 때 [leave].
 * 화면을 떠나면 꼭 stopLiveView를 불러 차가 프레임 보내기를 일찍 멈추게 한다.
 * 받은 장면은 메모리에만 두고 저장하지 않는다.
 *
 * @param scope 이 화면 동안 쓰는 코루틴 범위 ([leave]가 끝낸다)
 * @param background 화면이 닫힌 뒤에도 stopLiveView를 마치게 하는 범위
 */
class LiveViewSession(
    private val patientUid: String,
    private val alertId: String,
    private val api: LiveViewApi,
    private val scope: CoroutineScope,
    private val background: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
    private val tickMs: Long = 500L,
) {
    private val _state = MutableStateFlow(LiveViewState(now = clock()))
    val state: StateFlow<LiveViewState> = _state.asStateFlow()

    /** startLiveView를 불렀다 (서버가 보는 사람으로 적었을 수 있다 → 나갈 때 꼭 stop) */
    private var requested = false
    private var stopped = false
    private var job: Job? = null

    /** startLiveView → 프레임 듣기 + 시계 */
    fun start() {
        if (job != null) return
        requested = true
        job = scope.launch {
            val until = try {
                api.start(patientUid, alertId)
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                _state.update { it.copy(error = LiveViewRules.errorMessage((e as? LiveViewException)?.code)) }
                return@launch
            }
            _state.update { it.copy(until = until, startedAt = clock(), now = clock()) }
            launch {
                try {
                    api.frames(patientUid).collect { f ->
                        if (f != null) _state.update { it.copy(frame = f, lastFrameAt = clock()) }
                    }
                } catch (ce: CancellationException) {
                    throw ce
                } catch (e: Exception) {
                    _state.update { it.copy(error = "영상을 받지 못했어요") }
                }
            }
            while (true) {
                val now = clock()
                _state.update { it.copy(now = now) }
                if (now >= until) {
                    close() // 시간이 다 됐다 → 닫는다
                    break
                }
                delay(tickMs)
            }
        }
    }

    /** [끄기] 또는 시간 끝: 서버에 알리고 화면을 닫게 한다 */
    fun close() {
        _state.update { it.copy(closed = true) }
        stopOnServer()
        job?.cancel()
    }

    /** 화면을 떠날 때 (뒤로 가기 포함). 아직 안 껐으면 서버에 알린다 */
    fun leave() {
        stopOnServer()
        scope.cancel()
    }

    private fun stopOnServer() {
        if (!requested || stopped) return
        stopped = true
        background.launch {
            withContext(NonCancellable) { runCatching { api.stop(patientUid) } }
        }
    }
}
