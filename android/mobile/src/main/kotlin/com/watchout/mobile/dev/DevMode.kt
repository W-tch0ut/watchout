// 폰 앱 개발자 모드 켜고 끄기 (#139). 제목을 7번 누르면 바뀌고 폰 안에 기억한다.
// 개발용 버튼(낙상 테스트, 빛 신호 테스트 등)은 이 값이 켜져 있을 때만 보인다.
package com.watchout.mobile.dev

import android.content.Context
import com.watchout.gesture.TapCounter
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 폰 앱 개발자 모드 (#139). 화면 위 제목 "Watch-out"을 [TAPS]번 연달아 누르면 켜고, 다시 [TAPS]번 누르면 끈다.
 * 워치 앱의 개발자 모드(메뉴 제목 누르기)와 같은 방식이다 ([TapCounter]).
 *
 * 켜져 있을 때만 개발용 기능이 보인다. 예: 🚗 로봇카 탭의 "🆘 낙상 테스트(워치 없이)".
 * 폰에 저장해서 앱을 다시 켜도 그대로다. 계정과 상관없이 이 폰 전체에 적용된다.
 */
object DevMode {
    const val TAPS = 7

    private const val PREFS = "dev_mode"
    private const val KEY_ON = "on"

    private val _on = MutableStateFlow(false)
    val on: StateFlow<Boolean> = _on.asStateFlow()

    private val taps = TapCounter(required = TAPS)

    /** 앱이 켜질 때 한 번 ([com.watchout.mobile.WatchOutApp]) */
    fun load(context: Context) {
        _on.value = prefs(context).getBoolean(KEY_ON, false)
    }

    fun set(context: Context, on: Boolean) {
        _on.value = on
        prefs(context).edit().putBoolean(KEY_ON, on).apply()
    }

    /**
     * 제목을 한 번 눌렀다. 다 채우면 켜고 끈다.
     * @return 사용자에게 잠깐 보여 줄 말 (토스트). 보여 줄 게 없으면 null
     */
    @Synchronized
    fun onTitleTap(context: Context, nowMs: Long): String? {
        val left = taps.onTap(nowMs)
        if (left == 0) set(context, !_on.value)
        return tapMessage(left, _on.value)
    }

    /**
     * 누른 뒤 보여 줄 말. 처음 몇 번은 조용히 있다가(실수로 누른 사람이 놀라지 않게) 3번 남았을 때부터 알린다.
     * @param left 앞으로 더 눌러야 하는 횟수. 0이면 방금 바뀌었다
     * @param onNow 지금(바뀐 뒤) 개발자 모드가 켜져 있나
     */
    fun tapMessage(left: Int, onNow: Boolean): String? = when {
        left == 0 -> if (onNow) "🛠 개발자 모드를 켰어요" else "개발자 모드를 껐어요"
        left <= 3 -> "${left}번 더 누르면 개발자 모드 ${if (onNow) "끄기" else "켜기"}"
        else -> null
    }

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
