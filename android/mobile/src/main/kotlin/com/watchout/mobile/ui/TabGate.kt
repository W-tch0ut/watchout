// 연결 문지기 (#139): 로봇카 연결 전에는 앱 전체를 막고([CarGate]), 워치가 없으면 ✋ 탭을 막는다([TabGate]).
// 안드로이드에 의존하지 않아 JUnit으로 시험한다.

package com.watchout.mobile.ui

import com.watchout.gesture.LinkState

/**
 * 로봇카 연결하기 화면([CarRequiredScreen])으로 앱 전체를 막을까 (#139).
 * 로봇카가 연결되기 전에는 탭도 없이 연결하기 화면만 보인다. 닫을 수 없다.
 *
 * - 개발자 모드면 막지 않는다 (데모카로 시험하고, 로봇카 없이 화면을 볼 때).
 * - 연결 안 함(OFF) → 막는다.
 * - 연결됨 → 막지 않는다.
 * - 연결 중·끊김(CONNECTING·ERROR) → **한 번이라도 연결된 뒤면** 막지 않는다 (잠깐 끊긴 것. 화면의 [다시 시도]와
 *   연결 실패 알림이 알려 준다). 아직 한 번도 안 붙었으면 막는다 (처음 연결이 실패한 것).
 *
 * 안드로이드에 의존하지 않아서 JUnit으로 시험한다.
 */
object CarGate {
    /**
     * @param everConnected 이번에 로봇카를 고른 뒤 한 번이라도 연결됐나 (OFF가 되면 처음부터)
     */
    fun blocks(car: LinkState, everConnected: Boolean, devMode: Boolean): Boolean = when {
        devMode -> false
        car == LinkState.OFF -> true
        car == LinkState.CONNECTED -> false
        else -> !everConnected
    }
}

/**
 * 탭을 열기 전에 먼저 해야 할 연결 (#139). 로봇카는 [CarGate]가 앱 전체를 막으므로 여기서는 워치만 본다.
 *
 * ✋ 제스처 탭인데 워치가 연결돼 있지 않으면 **워치 연결하기** 화면([WatchConnectScreen])으로 덮는다.
 * 워치를 아직 확인 중이면(null) 막지 않는다 (확인하는 몇 초 동안 화면이 깜빡이지 않게).
 */
enum class TabGate {
    NONE,
    CONNECT_WATCH,
    ;

    companion object {
        fun of(tab: PatientTab, watchConnected: Boolean?): TabGate =
            if (tab == PatientTab.GESTURES && watchConnected == false) CONNECT_WATCH else NONE
    }
}
