// 보호자 화면에 그릴 로봇카 활동 한 줄 (#302). 안드로이드에 의존하지 않아 JUnit으로 시험한다.
package com.watchout.mobile.activity

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

object ActivityFormat {
    private val TIME = DateTimeFormatter.ofPattern("HH:mm")
    private val DATE_TIME = DateTimeFormatter.ofPattern("M/d HH:mm")

    /** 오늘이면 "14:03", 아니면 "12/15 14:03". 시각을 모르면 "방금" */
    fun time(millis: Long?, nowMillis: Long, zone: ZoneId = ZoneId.systemDefault()): String {
        millis ?: return "방금"
        val at = Instant.ofEpochMilli(millis).atZone(zone)
        val today = Instant.ofEpochMilli(nowMillis).atZone(zone).toLocalDate()
        return if (at.toLocalDate() == today) TIME.format(at) else DATE_TIME.format(at)
    }

    /** 한 줄: "14:03  ⌚ 워치 손짓 '부르기' → 이리 와". 못 보낸 것은 앞에 ⛔ (글 안에 까닭이 있다) */
    fun line(a: CarActivity, nowMillis: Long, zone: ZoneId = ZoneId.systemDefault()): String =
        time(a.createdAtMillis, nowMillis, zone) + "  " + (if (a.ok) "" else "⛔ ") + a.text
}
