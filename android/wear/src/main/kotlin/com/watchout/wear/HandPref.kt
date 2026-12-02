package com.watchout.wear

import android.content.Context
import androidx.core.content.edit
import com.watchout.gesture.WearingHand

/** 워치를 찬 손 설정. 개발자 메뉴에서 바꾸고([GestureToolViewModel]), 제스처 등록·인식이 읽는다 */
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
