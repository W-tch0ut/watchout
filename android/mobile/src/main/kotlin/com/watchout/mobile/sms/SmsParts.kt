// 긴 문자를 여러 통으로 나누기 (#194). 폰의 divideMessage가 권한 때문에 실패할 때 쓴다.
package com.watchout.mobile.sms

/**
 * 문자 하나를 보낼 수 있는 크기로 나눈다 (#194).
 *
 * 보통은 폰의 `SmsManager.divideMessage`를 쓰는데, 어떤 폰(2026-12-08 S24, U+)에서는 나눠야 할 만큼 긴 문자에서
 * 그 함수가 유심 정보(`getGroupIdLevel1`)를 읽으려다 전화 상태 권한이 없어 `SecurityException`을 낸다.
 * 그 권한은 민감해서 더 받지 않고, 그때만 이 함수로 직접 나눈다.
 *
 * 응급 문자는 한글이라 UCS-2(한 글자 2바이트)로 간다. 한 통은 **70자**, 나눠 보내면 이어 붙일 정보가 붙어 한 통에 **67자**다.
 * 영어만 있는 문자도 같은 기준으로 나눈다(GSM 7비트면 더 많이 들어가지만, 조금 더 잘게 나눌 뿐 틀리지는 않는다).
 * 이모지처럼 두 칸(서로게이트 쌍)인 글자는 가운데서 자르지 않는다.
 */
object SmsParts {
    /** UCS-2 한 통에 들어가는 글자(16비트 단위) 수 */
    const val SINGLE = 70

    /** 여러 통으로 나눌 때 한 통에 들어가는 글자 수 (이어 붙일 정보 6바이트를 뺀 값) */
    const val MULTI = 67

    fun split(text: String): ArrayList<String> {
        if (text.length <= SINGLE) return arrayListOf(text)
        val parts = ArrayList<String>()
        var start = 0
        while (start < text.length) {
            var end = minOf(start + MULTI, text.length)
            // 두 칸 글자의 앞 반쪽에서 끝나면 그 글자는 다음 통으로 넘긴다
            if (end < text.length && Character.isHighSurrogate(text[end - 1])) end--
            parts += text.substring(start, end)
            start = end
        }
        return parts
    }
}
