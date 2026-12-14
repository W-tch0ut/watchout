// 감지 서비스가 센서 값마다 보는 설정 묶음 (낙상 감지 켜짐, 개발자 모드, 화면 볼 때만 제스처 #141).
// SharedPreferences를 샘플마다 읽지 않게 값을 들고 있다가, 바뀌면 다시 읽는다.
package com.watchout.wear.core

import android.content.Context
import android.content.SharedPreferences
import com.watchout.gesture.CollectPause

/**
 * 감지 서비스가 센서 값마다 보는 설정 (낙상 감지 켜짐, 개발자 모드, 화면 켜졌을 때만 제스처).
 * 샘플마다 SharedPreferences를 읽지 않도록 값을 들고 있다가, 설정이 바뀌면 다시 읽는다.
 * 센서 스레드가 읽고 메인 스레드가 바꾸므로 @Volatile.
 */
class DetectionSettings(context: Context, private val onFallChanged: (on: Boolean) -> Unit = {}) {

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

    /** 도구 앱이 데이터를 모으는 동안 감지 쉬기 (#236, [CollectPauseStore]가 저장) */
    @Volatile
    private var collectPause: CollectPause = CollectPause.NONE

    /** 지금 데이터 모으기 때문에 제스처·낙상 감지를 쉬는 중인가. 끝 시각이 지나면 저절로 false */
    fun collectPaused(nowMs: Long = System.currentTimeMillis()): Boolean = collectPause.isPaused(nowMs)

    // SharedPreferences는 리스너를 약하게 붙잡으므로 필드로 들고 있어야 한다
    private val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> refresh() }

    /** 서비스 시작 때. 지금 값을 읽고 바뀌는 것을 듣는다 */
    fun register() {
        refresh()
        prefs.registerOnSharedPreferenceChangeListener(listener)
    }

    fun unregister() = prefs.unregisterOnSharedPreferenceChangeListener(listener)

    /**
     * 설정을 다시 읽는다. SharedPreferences 리스너는 메인 스레드에서 불린다.
     * 낙상 감지 켜짐이 바뀌면 [onFallChanged]를 부른다 (#259). 처음 읽을 때([register])는 기본값(켜짐)과 다를 때만.
     * - 꺼짐: 로봇카에 연결돼 있으면 서비스는 제스처 때문에 계속 도는데, 그때 "괜찮으세요?" 카운트다운이 그대로 흘러
     *   낙상 의심을 보내던 문제를 막는다
     * - CPU 깨워 두기는 낙상 감지가 켜져 있을 때만 한다 (제스처만이면 쥐지 않음)
     */
    private fun refresh() {
        val wasFallOn = fallOn
        fallOn = prefs.getBoolean(WatchOutService.KEY_FALL_ON, true)
        if (wasFallOn != fallOn) onFallChanged(fallOn)
        devMode = prefs.getBoolean(WatchOutService.KEY_DEV_MODE, false)
        gestureScreenOnly = prefs.getBoolean(WatchOutService.KEY_GESTURE_SCREEN_ONLY, true)
        fallModelOn = prefs.getBoolean(WatchOutService.KEY_FALL_MODEL_ON, true)
        collectPause = CollectPause.restore(System.currentTimeMillis(), prefs.getLong(CollectPauseStore.KEY_UNTIL, 0L))
    }
}
