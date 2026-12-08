// 되돌릴 수 없는 일(보호자 삭제·로봇카 연결 끊기·계정 초기화) 앞에서 따라 써야 하는 문장 (#113).
package com.watchout.mobile.safety

import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.guardian.GuardianValidator

/**
 * 되돌릴 수 없는 일의 안전장치 (#113). 인지 능력이 떨어진 분이 실수로 누르지 않게,
 * 긴 문장을 **똑같이 따라 써야** 진행된다 (팀 결정: 일부러 어렵게).
 * 화면은 [com.watchout.mobile.ui.TypedConfirmDialog]. 새 위험한 동작을 만들면 문장을 여기에 더한다.
 */
object SafetyPhrase {
    /** 보호자 삭제. 이름·번호가 들어 있어 누구를 지우는지 다시 보게 한다 */
    fun guardianRemoval(g: Guardian): String =
        "보호자와의 연결을 끊습니다. (${g.name}, ${GuardianValidator.formatPhone(g.phone)})"

    /** 로봇카 연결 끊기 */
    fun carDisconnect(carName: String): String = "로봇카와의 연결을 끊습니다. ($carName)"

    /** 계정 초기화. 이름이 들어 있어 누구 계정인지 다시 보게 한다 */
    fun accountReset(name: String): String = "계정을 초기화합니다. ($name)"

    /** 띄어쓰기 개수 차이와 앞뒤 공백은 봐준다. 글자는 똑같아야 한다 */
    fun matches(typed: String, phrase: String): Boolean = normalize(typed) == normalize(phrase)

    private fun normalize(s: String) = s.trim().replace(Regex("\\s+"), " ")
}
