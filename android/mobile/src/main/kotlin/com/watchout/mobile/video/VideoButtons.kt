// 보호자 응급 사진 화면의 영상 버튼을 보일지 정한다 (#200): 실시간 영상 24시간, 출동 영상 7일.
package com.watchout.mobile.video

import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.alert.EmergencyAlert

/**
 * [📹 실시간 영상 보기]·[⬇ 출동 영상 다운로드]를 보일지 (docs/guardian-video.md).
 * 로봇카가 확정한 알림([AlertSource.ROBOT])과 시험 알림([AlertSource.TEST], 시연에서 영상 화면을 보이려고,
 * 2026-12-16 사용자 결정). 로봇카가 확인 못 한 낙상 의심([AlertSource.UNCHECKED])은 차 영상이 없으니 숨긴다.
 * 폰 [테스트 응급 알림]처럼 로봇카 없이 만든 시험 알림은 버튼은 보여도 차가 영상을 보내지 않아 화면이 비어 있다.
 * 서버도 같은 기준으로 막는다 (이 판단은 화면용).
 */
object VideoButtons {
    /** 실시간 영상은 쓰러짐 확인 뒤 24시간까지 */
    const val LIVE_MAX_AGE_MS = 24 * 60 * 60 * 1000L

    /** 출동 영상은 서버에 7일 둔다 */
    const val DOWNLOAD_MAX_AGE_MS = 7 * LIVE_MAX_AGE_MS

    /** 영상 버튼을 보이는 알림 종류 (서버 firebase/functions/video.js VIDEO_SOURCES와 같다) */
    val SOURCES = setOf(AlertSource.ROBOT, AlertSource.TEST)

    data class Shown(val live: Boolean, val download: Boolean)

    /** 알림 [alert]에 지금([now]) 보일 버튼. 시각을 아직 모르면(방금 만든 알림) 방금으로 본다 */
    fun visible(alert: EmergencyAlert, now: Long): Shown {
        if (alert.source !in SOURCES) return Shown(live = false, download = false)
        val age = now - (alert.createdAtMillis ?: now)
        return Shown(live = age < LIVE_MAX_AGE_MS, download = age < DOWNLOAD_MAX_AGE_MS)
    }
}
