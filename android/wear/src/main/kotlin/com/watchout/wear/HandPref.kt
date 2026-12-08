// 워치를 찬 손(왼손/오른손) 설정 저장소.
// 개발자 메뉴에서 바꾸고, 제스처 등록·인식(DetectionPipeline·GestureCapture·도구 앱의 개발 도구)이 읽는다.
// 실제 앱과 도구 앱(#180)은 다른 앱이라 저장소가 따로다: 각 앱에서 따로 정한다.
// 손에 따라 센서 축을 뒤집어 같은 동작이 같은 모양이 되게 한다 (#41).
package com.watchout.wear

import android.content.Context
import androidx.core.content.edit
import com.watchout.gesture.WearingHand

/** 워치를 찬 손 설정. 실제 앱의 개발자 메뉴(MenuScreens)·도구 앱 메뉴에서 바꾸고, 제스처 등록·인식이 읽는다 */
object HandPref {
    private const val PREFS = "gesture_tool"
    private const val KEY_HAND = "hand"

    /** 저장된 값이 없거나 이상하면 왼손 */
    fun get(context: Context): WearingHand = runCatching {
        WearingHand.valueOf(prefs(context).getString(KEY_HAND, null) ?: "")
    }.getOrDefault(WearingHand.LEFT)

    fun set(context: Context, hand: WearingHand) {
        prefs(context).edit { putString(KEY_HAND, hand.name) }
    }

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
