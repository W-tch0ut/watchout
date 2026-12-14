package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol
import com.watchout.gesture.CarStatus

/**
 * 로봇카가 하던 일을 멈췄을 때 🚗 로봇카 탭에 띄우는 카드 (#269): 멈춘 까닭 + (할 수 있으면) 🔁 다시 하기.
 *
 * 로봇카는 저절로 다시 출발하지 않는다. 사람이 [다시 하기]를 눌러야 하고, 다시 할 수 있는지는 **차가 정한다**
 * (`status`의 `retry`). 폰은 그 값만 본다.
 *
 * @property reasonLabel 까닭의 짧은 글자 ("장애물" 등). 모르는 까닭이면 null → [message]만 보여 준다
 * @property message 차가 보낸 문구 (`msg`)
 * @property retryable 🔁 다시 하기 버튼을 보여 줄까
 */
data class StopNotice(val reason: String, val reasonLabel: String?, val message: String, val retryable: Boolean) {
    /** 카드 제목: "⏸ 멈췄어요 · 장애물" */
    val title: String get() = "⏸ 멈췄어요" + (reasonLabel?.let { " · $it" } ?: "")

    companion object {
        /**
         * 새 status를 받았을 때 카드를 어떻게 할까. 돌려준 값이 새 카드다 (null이면 닫음).
         * - 까닭(`reason`)이 있고 차가 서 있으면 → 그 까닭으로 새 카드
         * - 차가 다시 일하기 시작하면(`moving` 등) → 닫음
         * - `retry`를 따로 적어 보낸 status(예: 다시 하기를 거절, `retry:false`) → 까닭이 없으면 닫음
         * - 그 밖의 서 있는 status(까닭·retry 없이 "대기 중" 등) → 지금 카드 그대로
         *   (멈춘 뒤 팔을 접으며 보내는 안내 같은 말에 카드가 사라지지 않게)
         */
        fun next(current: StopNotice?, status: CarStatus): StopNotice? {
            if (!CarProtocol.isCarFree(status.state)) return null
            val reason = status.reason
            if (reason != null) {
                return StopNotice(
                    reason = reason,
                    reasonLabel = CarProtocol.stopReasonLabel(reason),
                    message = status.message,
                    retryable = status.retry == true,
                )
            }
            if (status.retry != null) return null
            return current
        }
    }
}
