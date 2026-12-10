package com.watchout.mobile.car

import android.content.Context

/** 로봇카 소리 안내 켜기·끄기 설정 (앱 🔊/🔇). 차(id)마다 저장, 처음은 켜짐 */
object SpeakerPrefs {
    private const val FILE = "car_speaker"

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun isOn(context: Context, carId: String): Boolean = prefs(context).getBoolean(carId, true)

    fun set(context: Context, carId: String, on: Boolean) {
        prefs(context).edit().putBoolean(carId, on).apply()
    }
}
