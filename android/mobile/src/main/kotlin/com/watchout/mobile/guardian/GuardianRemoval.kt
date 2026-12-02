package com.watchout.mobile.guardian

/**
 * 보호자 삭제 안전장치 (#113). 인지 능력이 떨어진 분이 실수로 보호자를 지우지 않게,
 * 긴 문장을 **똑같이 따라 써야** 지울 수 있다. 지우면 그 보호자에게 언제 지웠는지 문자로 알린다.
 */
object GuardianRemoval {
    /** 따라 써야 하는 문장. 이름·번호가 들어 있어 누구를 지우는지 다시 보게 한다 */
    fun phrase(g: Guardian): String =
        "보호자와의 연결을 끊습니다. (${g.name}, ${GuardianValidator.formatPhone(g.phone)})"

    /** 띄어쓰기 개수 차이와 앞뒤 공백은 봐준다. 글자는 똑같아야 한다 */
    fun matches(typed: String, g: Guardian): Boolean = normalize(typed) == normalize(phrase(g))

    private fun normalize(s: String) = s.trim().replace(Regex("\\s+"), " ")
}
