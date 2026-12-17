// 폰 앱 전체가 함께 보는 로봇카·워치 상태 저장소 (#105·#110·#142).
// CarLinkState(연결 상태 한 장)와 CarHub(연결·최근 일 기록·워치 제스처 목록·등록 진행·백업 JSON).
package com.watchout.mobile.car

import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarStatus
import com.watchout.gesture.GestureSummary
import com.watchout.gesture.LinkState
import com.watchout.gesture.RegState
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 폰 ↔ 로봇카 연결 상태. [message]는 로봇카가 보낸 지금 하는 일(또는 끊긴 이유).
 * [carState]는 로봇카 `status`의 `state`(idle·moving·checking 등) 그대로. 로봇카가 아직 안 보냈으면 null.
 * 워치에 같이 넘겨서, 로봇카가 도착하면 "이리 와" 빛 신호를 끈다 (#105).
 */
data class CarLinkState(
    val state: LinkState = LinkState.OFF,
    val car: CarInfo? = null,
    val message: String = "",
    val carState: String? = null,
    /** 차가 아이디·비밀번호로 접속을 거절했으면 무엇 때문인지 (#189). 아니면 null */
    val loginPrompt: LoginPrompt? = null,
    /**
     * 로봇카가 주인 앞인가 (차 `at_owner`, #297). true면 가져와·물어와 때 워치·폰 빛 신호를 켜지 않는다.
     * 연결돼 있고 차가 알려 줬을 때만 true. 끊기거나 모르면 false (빛을 켜는 쪽이 안전하다)
     */
    val carAtOwner: Boolean = false,
)

/**
 * 워치에 다시 알릴 만큼 바뀌었나 (#260). 시각(ts)만 다른 같은 상태는 알리지 않는다.
 *
 * - 연결 상태(state)·차·로봇카 state(`car_state`, 워치 빛 끄기 #105)·주인 앞(`at_owner`, #297)·비밀번호 팝업이 바뀌면 알린다.
 * - 연결됐을 때는 로봇카 문구(msg)가 바뀌어도 알린다 (워치가 "지금 하는 일"로 보여 준다, 실제 일이 있을 때만 온다).
 * - 끊긴 동안의 이유 문구("연결 실패: …")만 바뀐 것은 알리지 않는다: 차가 꺼진 밤에 다시 연결을 시도할 때마다
 *   급한 Data Layer 동기화로 폰·워치를 깨우던 원인이다.
 */
fun CarLinkState.changedForWatch(before: CarLinkState): Boolean =
    state != before.state || car?.name != before.car?.name || carState != before.carState ||
        carAtOwner != before.carAtOwner || loginPrompt != before.loginPrompt || (state == LinkState.CONNECTED && message != before.message)

/** 로봇카 비밀번호 팝업을 띄우는 까닭 (#189) */
enum class LoginPrompt {
    /** 비밀번호 없이 접속했는데 차가 비밀번호를 요구한다 */
    REQUIRED,

    /** 저장된 아이디·비밀번호로 접속했는데 맞지 않다 */
    WRONG,
}

/**
 * 폰 앱 전체가 함께 보는 로봇카·워치 상태.
 *
 * 값을 바꾸는 쪽: [CarConnectionService](로봇카 연결), [WatchMessageListener](워치가 보낸 것).
 * 보는 쪽: 화면(ViewModel). StateFlow라서 여러 스레드에서 바꿔도 안전하고, 바뀌면 화면이 다시 그려진다.
 */
object CarHub {

    // ── 화면이 보는 값 ──

    val link = MutableStateFlow(CarLinkState())

    /** 최근 일 (워치 제스처 → 명령 전달, 낙상 등). 최신이 앞 */
    val events = MutableStateFlow<List<String>>(emptyList())

    /** 워치에 등록된 내 제스처. 아직 못 받았으면 null */
    val gestures = MutableStateFlow<List<GestureSummary>?>(null)

    /** 워치가 알려준 제스처 등록 진행 상황 */
    val reg = MutableStateFlow<RegState?>(null)

    /** 백업하려고 워치에 달라고 한 제스처 전체(JSON). 받기 전에는 null (#110) */
    val gestureExport = MutableStateFlow<String?>(null)

    /**
     * 로봇카가 보낸 status 하나하나 (#205). [link]는 같은 값이면 다시 알리지 않아서,
     * 조종 중 "장애물 때문에 못 가요"가 2초 뒤 또 와도 화면이 모른다. 그래서 받을 때마다 흘려보낸다.
     */
    val carStatus = MutableSharedFlow<CarStatus>(extraBufferCapacity = 8)


    // ── 최근 일 기록 ──

    fun log(message: String) {
        val time = SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(Date())
        events.update { (listOf("$time $message") + it).take(MAX_EVENTS) }
    }

    /** 마지막으로 기록에 남긴 로봇카 status 문구 (같은 말이 되풀이되면 한 번만 남긴다). 통신 스레드·화면이 같이 쓴다 */
    @Volatile
    private var lastCarStatus: String? = null

    /**
     * 🕹 조이스틱 조종 중인가 (#281). 화면([CarViewModel])이 조종 시작·끝에 바꾸고, 통신 스레드가 읽는다.
     * 조종 중에는 손을 대고 뗄 때마다 로봇카가 "🎮 조종 중"·멈춤 답을 보내 기록이 그것으로 덮인다
     * (2026-12-15 사용자: 조종은 시작·끝·장애물만 남겨 달라).
     */
    @Volatile
    var driving: Boolean = false

    /**
     * 🛑 강제 정지 뒤 아직 안 풀렸다고 보나 (#301). 강제 정지를 보내면 true, 폰을 거쳐 사람이 새 명령(멈춤이 아닌 것,
     * 출처가 팔·보호자가 아닌 것)을 보내면 false. 차 노드도 같은 규칙으로 잠금을 푼다(`_estopped`).
     * 차가 아직 강제 정지 상태를 알려 주지 않아(#299) 폰이 보낸 것으로 어림한다.
     */
    val estopped = MutableStateFlow(false)

    /**
     * 조종 중 기록에서 뺄 로봇카 상태 (#281): 움직이는 중(`moving`)과 멈춤 답(`idle`).
     * 장애물로 막힘(`stopped`), 낙상 확인(`checking`) 같은 나머지는 조종 중에도 남긴다.
     */
    fun quietWhileDriving(state: String?): Boolean = state == STATE_MOVING || state == STATE_IDLE

    /**
     * 로봇카가 status로 보낸 문구도 기록에 남긴다 (#142).
     * 위쪽 연결 줄은 새 문구로 덮어써서 지나간 단계(예: "집 앞으로 가는 중" → "뒤로 주차하는 중")가 안 보이기 때문.
     * 빈 문구와 바로 전과 같은 문구는 건너뛴다. 조이스틱 조종 중에는 [quietWhileDriving] 상태도 건너뛴다
     * (그때는 "바로 전 문구"도 바꾸지 않아서, 장애물 알림이 되풀이돼도 한 번만 남는다). 남겼으면 true.
     */
    @Synchronized
    fun logCarStatus(message: String, state: String? = null): Boolean {
        val text = message.trim()
        if (driving && quietWhileDriving(state)) return false
        if (text.isEmpty() || text == lastCarStatus) return false
        lastCarStatus = text
        log("🚗 $text")
        return true
    }

    /** 연결을 새로 만들 때 부른다: 다음 문구는 같은 말이어도 다시 남긴다 */
    @Synchronized
    fun resetCarStatus() {
        lastCarStatus = null
    }

    // 집 가기 한 번에 단계 문구가 7~8개라, 다른 기록이 바로 밀려나지 않게 넉넉히
    private const val MAX_EVENTS = 20

    private const val STATE_MOVING = "moving"
    private const val STATE_IDLE = "idle"
}
