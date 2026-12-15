// 🆘 낙상 화면 (#275, 2026-12-15 사용자 결정): 환자 폰에서 낙상이 의심되면 앱 화면 대신 빨간 전체 화면을 띄울지·무엇을 쓸지 정한다.
// 안드로이드에 기대지 않아서 PC에서 테스트한다. 화면은 ui/FallAlarmScreen.kt, 버튼 일은 FallAlarmActions가 한다.
package com.watchout.mobile.emergency

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.Json
import com.watchout.mobile.car.ForwardResult
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

/**
 * 빨간 낙상 화면 한 장의 내용.
 * @property startedAt 낙상 의심을 받은 이 폰 시각 (화면에 "○분 전"을 보인다)
 * @property title 큰 글자 ("🆘 낙상 감지 중" 등)
 * @property detail 지금 어디까지 했나 (로봇카가 확인하러 가는 중, 보호자에게 알렸어요 …)
 * @property alertId 보호자에게 보낸 알림 id. 아직 없으면 null. [상황 종료]·[직접 신고]를 이 알림에 남긴다
 * @property test 시험 버튼으로 시작한 낙상 (화면에 "테스트"를 붙인다)
 */
data class FallAlarmState(
    val startedAt: Long,
    val title: String,
    val detail: String,
    val alertId: String? = null,
    val test: Boolean = false,
)

/**
 * 환자 폰의 빨간 낙상 화면 상태 (앱에 하나, AppContainer).
 *
 * - **여는 때**: 진짜 낙상 의심(우리 워치 감지·갤럭시 낙상·시험 버튼)을 로봇카로 보냈거나 못 보냈을 때([onForwarded]).
 *   "보러 오기"(check)는 조용히 오는 것이라 열지 않는다 (#45). 워치에서 [괜찮아요]로 끈 낙상은 폰까지 오지 않는다.
 * - **바꾸는 때**: 로봇카 결과·보호자 알림 결과가 오면 글을 바꾼다([onUpdate]). 화면이 닫혀 있으면 다시 열지 않는다.
 * - **닫는 때**: 환자가 [상황 종료]·[직접 신고]를 누르거나([close]), 보호자가 그 알림을 마무리했을 때([onClosedByGuardian]).
 *   결과가 "쓰러지지 않았어요"여도 저절로 닫지 않는다: 환자가 직접 [상황 종료]를 눌러 끝낸다.
 */
class FallAlarm(private val clock: () -> Long = System::currentTimeMillis) {
    private val _state = MutableStateFlow<FallAlarmState?>(null)
    val state: StateFlow<FallAlarmState?> = _state.asStateFlow()

    /** 낙상 의심 [json]을 로봇카로 보낸 결과 [route]. 진짜 낙상 의심이면 화면을 연다(이미 열려 있으면 글만 바꾼다) */
    fun onForwarded(json: String, route: FallRoute) {
        if (CarProtocol.isCheckIn(json)) return
        val source = CarProtocol.parseFallSuspected(json)?.source
        val detail = when (route.result) {
            ForwardResult.SENT -> CHECKING
            else -> route.alert?.text ?: FallRouter.NOT_DELIVERED
        }
        _state.update { old ->
            old?.copy(detail = detail)
                ?: FallAlarmState(clock(), TITLE, detail, test = RobotFallHandler.isTestSource(source))
        }
    }

    /**
     * 로봇카 결과·보호자 알림 결과로 글을 바꾼다. 닫혀 있으면 아무것도 하지 않는다 (다시 열지 않는다).
     * "보러 오기" 결과처럼 폰 알림이 없는 결과([ResultRoute.alert] null)는 무시한다.
     */
    fun onUpdate(route: ResultRoute) {
        val alert = route.alert ?: return
        _state.update { old ->
            old?.copy(title = titleOf(alert.title), detail = alert.text, alertId = route.alertId ?: old.alertId)
        }
    }

    /**
     * 낙상 화면이 떠 있는 동안 로봇카로 보내지 않을 명령인가 (2026-12-15 사용자 결정): 이리 와·조이스틱·워치 제스처·채팅 등
     * **멈춤 말고 전부**. 멈춤(`stop`, 강제 정지 포함)은 늘 보낸다 (멈춤 명령이 가장 먼저, CLAUDE.md).
     * 끝내는 길은 [상황 종료]·[직접 신고]뿐이고, 그 "팔 접고 집으로"는 화면을 닫은 뒤에 보내 막히지 않는다.
     */
    fun blocks(commandJson: String): Boolean {
        if (_state.value == null) return false
        val cmd = runCatching { Json.parseFlat(commandJson)["cmd"] }.getOrNull()
        return cmd != STOP_CMD
    }

    /** 환자가 버튼으로 끝냈다. 닫기 전 내용을 돌려준다 (이미 닫혀 있으면 null: 두 번 눌러도 한 번만 처리) */
    fun close(): FallAlarmState? = _state.getAndSet(null)

    /** 보호자가 알림 [alertId]를 마무리했다 → 그 낙상 화면이면 닫는다. 알림 id를 아직 모르는 화면도 닫는다(같은 낙상) */
    fun onClosedByGuardian(alertId: String) {
        _state.update { old -> if (old == null || old.alertId == null || old.alertId == alertId) null else old }
    }

    companion object {
        const val TITLE = "🆘 낙상 감지 중"

        /** 낙상 화면 중에도 보내는 단 하나의 명령 */
        private const val STOP_CMD = "stop"
        const val CHECKING = "로봇카가 확인하러 가고 있어요. 괜찮으면 [상황 종료]를 눌러 주세요."

        /** 결과가 오면 위 큰 글자: 보호자에게 알렸으면 그렇게, 아니면 "낙상 감지 중" 그대로 */
        fun titleOf(alertTitle: String): String = when {
            alertTitle.contains("알렸어요") -> "🆘 보호자에게 알렸어요"
            alertTitle.contains("보이지 않았어요") -> "🆘 쓰러진 모습은 안 보였어요"
            else -> TITLE
        }
    }
}

private fun <T> MutableStateFlow<T>.getAndSet(value: T): T {
    while (true) {
        val old = this.value
        if (compareAndSet(old, value)) return old
    }
}
