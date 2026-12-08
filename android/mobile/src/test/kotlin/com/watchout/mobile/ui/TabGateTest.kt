// [CarGate]·[TabGate] 테스트 (#139): 로봇카·워치 연결 화면으로 막을지.

package com.watchout.mobile.ui

import com.watchout.gesture.LinkState
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** 로봇카 연결하기 화면(앱 전체)과 워치 연결하기 화면(✋ 탭) (#139) */
class TabGateTest {

    @Test
    fun `로봇카를 연결하지 않았으면 앱 전체를 막는다`() {
        assertTrue(CarGate.blocks(LinkState.OFF, everConnected = false, devMode = false))
    }

    @Test
    fun `개발자 모드면 로봇카 없이도 막지 않는다 (데모카)`() {
        assertFalse(CarGate.blocks(LinkState.OFF, everConnected = false, devMode = true))
        assertFalse(CarGate.blocks(LinkState.ERROR, everConnected = false, devMode = true))
    }

    @Test
    fun `연결되면 막지 않는다`() {
        assertFalse(CarGate.blocks(LinkState.CONNECTED, everConnected = true, devMode = false))
    }

    @Test
    fun `처음 연결 중이거나 처음 연결이 실패하면 계속 막는다`() {
        assertTrue(CarGate.blocks(LinkState.CONNECTING, everConnected = false, devMode = false))
        assertTrue(CarGate.blocks(LinkState.ERROR, everConnected = false, devMode = false))
    }

    @Test
    fun `한 번 연결된 뒤 잠깐 끊기면 막지 않는다`() {
        assertFalse(CarGate.blocks(LinkState.ERROR, everConnected = true, devMode = false))
        assertFalse(CarGate.blocks(LinkState.CONNECTING, everConnected = true, devMode = false))
    }

    @Test
    fun `워치가 없으면 제스처 탭만 워치 연결하기`() {
        assertEquals(TabGate.CONNECT_WATCH, TabGate.of(PatientTab.GESTURES, watchConnected = false))
        assertEquals(TabGate.NONE, TabGate.of(PatientTab.CHAT, watchConnected = false))
        assertEquals(TabGate.NONE, TabGate.of(PatientTab.CAR, watchConnected = false))
    }

    @Test
    fun `워치를 아직 확인 중이면 막지 않는다`() {
        assertEquals(TabGate.NONE, TabGate.of(PatientTab.GESTURES, watchConnected = null))
    }
}
