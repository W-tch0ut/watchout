// 폰 앱 개발자 모드 (#139, #254). 사용자용(user) 빌드에는 없고, 개발자용(dev) 빌드는 켜진 채로 시작한다.
// 개발용 버튼(낙상 테스트, 빛 신호 테스트 등)은 이 값이 켜져 있을 때만 보인다.
package com.watchout.mobile.dev

import android.content.Context
import com.watchout.gesture.TapCounter
import com.watchout.mobile.BuildConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 폰 앱 개발자 모드. 빌드 두 종류(`mobile/build.gradle.kts`의 product flavor, #254)마다 다르다.
 * - 사용자용(user): 늘 꺼짐. 제목을 아무리 눌러도 켜지지 않는다 ([available] = false)
 * - 개발자용(dev): **켜진 채로 시작**한다. 화면 위 제목 "Watch-out"을 [TAPS]번 연달아 누르면 일반 모드(사용자가 보는 화면)로
 *   바꿔 시험하고, 다시 [TAPS]번 누르면 개발자 모드로 돌아온다. 고른 것은 폰에 저장해서 앱을 다시 켜도 그대로다.
 *
 * 켜져 있을 때만 보이는 것: 🚗 로봇카 탭의 "🆘 낙상 테스트(워치 없이)"·"💡 빛 신호 테스트"·"⌚ 갤럭시 낙상 알림 흉내",
 * 확인 없이 끊기, 로봇카 없이 탭 보기([com.watchout.mobile.ui.CarGate]), 제목 옆 "🛠 개발자 모드".
 * 워치 앱의 개발자 모드(메뉴 제목 누르기)와 같은 방식이다 ([TapCounter]).
 */
object DevMode {
    const val TAPS = 7

    /** 이 빌드에 개발자 모드가 있나. 개발자용 빌드만 true */
    val available: Boolean = BuildConfig.DEV_BUILD

    private const val PREFS = "dev_mode"
    private const val KEY_ON = "on"

    private val _on = MutableStateFlow(available)
    val on: StateFlow<Boolean> = _on.asStateFlow()

    private val taps = TapCounter(required = TAPS)

    /** 앱이 켜질 때 한 번 ([com.watchout.mobile.WatchOutApp]). 개발자용 빌드는 저장된 값이 없으면 켜짐 */
    fun load(context: Context) {
        _on.value = startsOn(available, saved = if (available) prefs(context).getBoolean(KEY_ON, true) else null)
    }

    fun set(context: Context, on: Boolean) {
        if (!available) return
        _on.value = on
        prefs(context).edit().putBoolean(KEY_ON, on).apply()
    }

    /**
     * 제목을 한 번 눌렀다. 다 채우면 개발자 모드 ↔ 일반 모드를 바꾼다. 사용자용 빌드에서는 아무 일도 없다.
     * @return 사용자에게 잠깐 보여 줄 말 (토스트). 보여 줄 게 없으면 null
     */
    @Synchronized
    fun onTitleTap(context: Context, nowMs: Long): String? {
        if (!available) return null
        val left = taps.onTap(nowMs)
        if (left == 0) set(context, !_on.value)
        return tapMessage(left, _on.value)
    }

    /**
     * 앱을 켤 때 개발자 모드인가.
     * @param saved 개발자용 빌드에서 전에 고른 값 (없으면 null → 켜짐)
     */
    fun startsOn(available: Boolean, saved: Boolean?): Boolean = available && (saved ?: true)

    /**
     * 누른 뒤 보여 줄 말. 처음 몇 번은 조용히 있다가(실수로 누른 사람이 놀라지 않게) 3번 남았을 때부터 알린다.
     * @param left 앞으로 더 눌러야 하는 횟수. 0이면 방금 바뀌었다
     * @param onNow 지금(바뀐 뒤) 개발자 모드가 켜져 있나
     */
    fun tapMessage(left: Int, onNow: Boolean): String? = when {
        left == 0 -> if (onNow) "🛠 개발자 모드로 바꿨어요" else "일반 모드로 바꿨어요 (사용자 화면). 제목을 ${TAPS}번 누르면 돌아와요"
        left <= 3 -> "${left}번 더 누르면 ${if (onNow) "일반 모드" else "개발자 모드"}"
        else -> null
    }

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
