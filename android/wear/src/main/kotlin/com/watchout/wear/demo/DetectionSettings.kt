// 감지 서비스가 센서 값마다 보는 설정 묶음 (낙상 감지 켜짐, 개발자 모드, 화면 볼 때만 제스처 #141).
// SharedPreferences를 샘플마다 읽지 않게 값을 들고 있다가, 바뀌면 다시 읽는다.
package com.watchout.wear.demo

import android.content.Context
import android.content.SharedPreferences

/**
 * 감지 서비스가 센서 값마다 보는 설정 (낙상 감지 켜짐, 개발자 모드, 화면 켜졌을 때만 제스처).
 * 샘플마다 SharedPreferences를 읽지 않도록 값을 들고 있다가, 설정이 바뀌면 다시 읽는다.
 * 센서 스레드가 읽고 메인 스레드가 바꾸므로 @Volatile.
 */
class DetectionSettings(context: Context) {

    private val prefs = context.getSharedPreferences(WatchOutService.PREFS, Context.MODE_PRIVATE)

    @Volatile
    var fallOn: Boolean = true
        private set

    @Volatile
    var devMode: Boolean = false
        private set

    /** 화면이 켜져 있을 때만 제스처를 받는다 (기본 켜짐). 낙상·보러 오기는 이 설정과 상관없이 늘 본다 */
    @Volatile
    var gestureScreenOnly: Boolean = true
        private set

    /** 학습한 낙상 모델(#163)이 낙상 같다고 보면 로봇카가 보러 온다 (기본 켜짐) */
    @Volatile
    var fallModelOn: Boolean = true
        private set

    // SharedPreferences는 리스너를 약하게 붙잡으므로 필드로 들고 있어야 한다
    private val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> refresh() }

    /** 서비스 시작 때. 지금 값을 읽고 바뀌는 것을 듣는다 */
    fun register() {
        refresh()
        prefs.registerOnSharedPreferenceChangeListener(listener)
    }

    fun unregister() = prefs.unregisterOnSharedPreferenceChangeListener(listener)

    private fun refresh() {
        fallOn = prefs.getBoolean(WatchOutService.KEY_FALL_ON, true)
        devMode = prefs.getBoolean(WatchOutService.KEY_DEV_MODE, false)
        gestureScreenOnly = prefs.getBoolean(WatchOutService.KEY_GESTURE_SCREEN_ONLY, true)
        fallModelOn = prefs.getBoolean(WatchOutService.KEY_FALL_MODEL_ON, true)
    }
}
