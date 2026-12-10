// 워치 앱의 알림 채널 id와 알림 id 목록. 겹치면 서로 덮으니 새 알림은 여기에 겹치지 않게 추가한다.
package com.watchout.wear.core

/**
 * 워치 앱의 알림 id와 알림 채널 id를 한곳에 모은다.
 * id가 겹치면 한 알림이 다른 알림을 덮거나 지운다. 새 알림은 여기에 겹치지 않는 값으로 추가한다.
 */
object Notifications {
    // ---------- 채널 ----------

    /** 감지 서비스가 도는 동안 계속 떠 있는 알림 ([WatchOutService]) */
    const val CH_ONGOING = "ongoing"

    /** 낙상 의심·결과 알림 ([WatchOutService]) */
    const val CH_FALL = "fall"

    /** 폰에서 온 일로 앱을 여는 알림 ([PhoneLink.notify]) */
    const val CH_PHONE = "phone"

    /** 도구 앱 데이터 모으기 기록 중 알림 (#236, 도구 앱의 CollectService) */
    const val CH_COLLECT = "collect"

    /** 실제 앱: 도구 앱이 데이터를 모으는 동안 감지 멈춤 알림 (#236, [CollectPauseStore]) */
    const val CH_COLLECT_PAUSE = "collect_pause"

    // ---------- 알림 id ----------

    const val ID_ONGOING = 1
    const val ID_FALL = 2

    /** 백그라운드라 감지 시작이 막혔을 때 "눌러서 시작" ([PhoneLink]) */
    const val ID_PENDING = 3

    /** 빛 신호 (#102, [Beacon]) */
    const val ID_BEACON = 4

    /** 폰에서 시작한 제스처 등록 ([RemoteRegistrar]). 전에는 빛 신호와 같은 4라서 서로 덮었다 */
    const val ID_REG = 5

    /** 도구 앱 데이터 모으기 기록 중 (#236, 도구 앱의 CollectService) */
    const val ID_COLLECT = 6

    /** 실제 앱: 데이터 모으는 중이라 제스처·낙상 감지 멈춤 (#236, [CollectPauseStore]) */
    const val ID_COLLECT_PAUSE = 7
}
