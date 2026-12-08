// 화면과 백그라운드 서비스가 함께 보는 앱 상태 (Compose 상태, 메인 스레드에서만 바꾼다).
// 로봇카 연결(폰이 알려 줌), 최근 기록, 낙상 화면, 빛 신호(#102), 제스처 등록, 펫 채팅(#113) 상태와
// 그 상태를 담는 작은 데이터 클래스(FallUi, BeaconUi, ChatLine, VoicePhase)가 있다.
package com.watchout.wear.demo

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.ImageBitmap
import com.watchout.gesture.RegState
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 데모 화면과 백그라운드 서비스가 함께 보는 상태.
 *
 * 연결 상태는 폰이 알려준다(워치는 로봇카와 직접 연결하지 않는다, [PhoneLink]).
 * 서비스가 값을 바꾸고 화면은 그리기만 한다. Compose 상태라서 값이 바뀌면 화면이 저절로 다시 그려진다.
 * 값은 화면 스레드에서만 바꾼다. (다른 스레드에서는 [onMain]으로 넘겨서 바꾼다)
 */
object DemoState {
    enum class Connection { OFF, CONNECTING, CONNECTED, ERROR }

    /** 최근 기록([events])을 몇 줄까지 둘지 */
    private const val MAX_EVENTS = 8

    // ── 로봇카 연결 (폰이 알려 준다) ──

    /** 폰 ↔ 로봇카 연결 상태 (폰이 알려준다) */
    var connection by mutableStateOf(Connection.OFF)
    var connectionMessage by mutableStateOf("")
    var carName by mutableStateOf<String?>(null)

    /** 로봇카가 지금 하는 일 ("사용자 쪽으로 다가갑니다" 등) */
    var carStatus by mutableStateOf("")

    /** 폰 앱 모드 ("patient" / "guardian" / ""). 보호자면 감지를 끄고 안내만 (#113) */
    var role by mutableStateOf("")

    // ── 기록·낙상·빛 신호 ──

    /** 최근 일어난 일 (제스처 인식, 명령 전송, 낙상 등). 최신이 앞 */
    val events = mutableStateListOf<String>()

    var fall by mutableStateOf<FallUi?>(null)

    /** 빛 신호(#102) 깜빡임 상태. null이면 꺼짐. [Beacon]이 바꾼다 */
    var beacon by mutableStateOf<BeaconUi?>(null)

    // ── 내 제스처 ──

    /** 내 제스처 목록이 바뀌면 올린다. 서비스가 보고 다시 읽는다 */
    var gesturesVersion by mutableIntStateOf(0)

    /** 폰에서 시작한 제스처 등록 진행 상황 (null이면 등록 중 아님) */
    var remoteReg by mutableStateOf<RegState?>(null)

    /** 내 제스처를 등록하는 동안에는 백그라운드 인식을 잠시 멈춘다. 바꾸기는 [setRegistering]으로 */
    var registering by mutableStateOf(false)
        private set
    private val registeringOwners = mutableSetOf<Any>()

    // ── 펫 채팅 (#113) ──

    /** 펫 채팅 최근 대화 (#113). 폰이 보내 준다. 오래된 것이 앞 */
    var chat by mutableStateOf<List<ChatLine>>(emptyList())

    /** 채팅 🎤: 받아쓰기 단계 (#113). 메시지 앱처럼 ✈ → 말하기 → ✈ → 글 확인 → ✈ 보내기 */
    var voicePhase by mutableStateOf(VoicePhase.IDLE)

    /** 받아쓴 글 (보내기 전 확인용) */
    var voiceDraft by mutableStateOf<String?>(null)

    /** 로봇카 프로필 사진 (폰 설정에서 정한 것, 96px). 없으면 기본 그림 (#113) */
    var petAvatar by mutableStateOf<ImageBitmap?>(null)

    /** 워치에서 보냈는데 폰 답을 아직 못 받은 말 */
    var chatPending by mutableStateOf<String?>(null)

    // ── 상태 바꾸기 ──

    /**
     * 등록을 시작·끝낸 쪽([owner])을 기억한다. 워치 등록과 폰 등록이 겹쳐도
     * 한쪽이 끝났다고 다른 쪽이 등록 중인데 인식이 다시 켜지지 않게, 하나라도 등록 중이면 true.
     * 같은 [owner]가 두 번 끝내도 괜찮다.
     */
    fun setRegistering(owner: Any, on: Boolean) {
        if (on) registeringOwners.add(owner) else registeringOwners.remove(owner)
        registering = registeringOwners.isNotEmpty()
    }

    fun log(message: String) {
        val time = SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(Date())
        events.add(0, "$time $message")
        while (events.size > MAX_EVENTS) events.removeAt(events.lastIndex)
    }
}

/** 메뉴·연결 화면에 보여줄 한 줄 요약 */
fun DemoState.connectionSummary(): String = when (connection) {
    DemoState.Connection.OFF -> "연결 안 됨"
    DemoState.Connection.CONNECTING -> connectionMessage.ifEmpty { "연결 중…" }
    DemoState.Connection.CONNECTED -> "${carName ?: "로봇카"} 연결됨"
    DemoState.Connection.ERROR -> "끊김: $connectionMessage"
}

/**
 * 빛 신호 화면에 보여줄 상태.
 * @property bright 지금 흰 화면인가 (false면 검은 화면)
 * @property test 개발자 모드 "빛 신호 테스트"인가 (로봇카에 명령을 보내지 않는다)
 */
data class BeaconUi(val bright: Boolean, val test: Boolean)

/** 낙상 알림 화면에 보여줄 상태 */
data class FallUi(val phase: Phase, val secondsLeft: Int, val message: String) {
    enum class Phase { ASKING, SENT, CONFIRMED, NOT_CONFIRMED, CANCELLED }
}

/** 펫 채팅 한 줄 (#113). [user]가 false면 펫(멍멍이)의 답장 */
data class ChatLine(val user: Boolean, val text: String, val command: String?, val fromWatch: Boolean, val timeMs: Long = 0)

/** 워치 채팅 🎤 받아쓰기 단계 */
enum class VoicePhase { IDLE, RECORDING, TRANSCRIBING, CONFIRM }
