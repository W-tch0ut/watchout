// 보호자 질문에 환자 폰이 보낼 상태 답장 글 만들기 (#113, 순수 함수).

package com.watchout.mobile.chat

/** 보호자에게 보낼 상태 답장 ([GuardianRelay]). 순수 함수라 PC에서 테스트한다 */
object StatusReport {
    fun compose(patientName: String, petName: String, carConnected: Boolean, carStatus: String, lastEvent: String?): String =
        buildString {
            append("${petName}예요. ")
            if (carConnected) {
                append("지금 ${patientName}님 곁에 있어요.")
                if (carStatus.isNotBlank()) append(" 로봇카 상태: $carStatus.")
            } else {
                append("지금은 로봇카가 ${patientName}님 폰과 연결돼 있지 않아요.")
            }
            lastEvent?.takeIf { it.isNotBlank() }?.let { append("\n최근 기록: $it") }
        }
}
