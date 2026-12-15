package com.watchout.mobile.car

import android.content.Context
import com.watchout.gesture.CarProtocol

/** 로봇카 소리 안내 켜기·끄기·크기 설정 (앱 🔊/🔇). 차(id)마다 저장, 처음은 켜짐·크기 75% (#254) */
object SpeakerPrefs {
    private const val FILE = "car_speaker"

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun isOn(context: Context, carId: String): Boolean = prefs(context).getBoolean(carId, true)

    fun set(context: Context, carId: String, on: Boolean) {
        prefs(context).edit().putBoolean(carId, on).apply()
    }

    /** 소리 크기 (%, [CarProtocol.SPEAKER_VOLUMES]). 켜기·끄기와 다른 칸에 둔다: 차 id 뒤에 붙인 키 */
    fun volume(context: Context, carId: String): Int =
        prefs(context).getInt(volumeKey(carId), CarProtocol.SPEAKER_VOLUME_DEFAULT).coerceIn(0, 100)

    fun setVolume(context: Context, carId: String, volume: Int) {
        prefs(context).edit().putInt(volumeKey(carId), volume.coerceIn(0, 100)).apply()
    }

    private fun volumeKey(carId: String) = "$carId#volume"
}
