// 마지막으로 연결한 로봇카를 기억하는 곳 (#216): 서비스가 죽었다 살아나거나 폰을 다시 켰을 때 같은 차에 다시 붙는다.
package com.watchout.mobile.car

import android.content.Context
import androidx.core.content.edit
import com.watchout.gesture.CarInfo

/**
 * 마지막으로 연결한 로봇카 (#216). 실제는 [PrefsLastCarStore], 시험은 가짜.
 *
 * - 화면에서 연결하면 [save], 사용자가 [연결 끊기]를 누르면 [clear]. 그 사이에는 늘 이 차에 다시 붙는다:
 *   안드로이드가 서비스를 죽였다가 다시 살릴 때(START_STICKY), 폰을 다시 켰을 때([CarBootReceiver]),
 *   워치 낙상이 왔는데 서비스가 없을 때. 워치 낙상을 폰이 받아 로봇카로 넘기려면 연결이 늘 살아 있어야 한다.
 * - 로그아웃해도 지우지 않는다: 로봇카 연결은 계정이 아니라 이 폰에 딸린 것이고, 로그인하지 않아도
 *   로봇카는 낙상을 확인하러 간다 (보호자 알림만 "로그인이 필요해요").
 */
interface LastCarStore {
    fun get(): CarInfo?
    fun save(car: CarInfo)
    fun clear()
}

/** 앱 전용 저장소(SharedPreferences). 앱 백업·기기 이전에서 빠진다 (`allowBackup="false"`, data_extraction_rules) */
class PrefsLastCarStore(context: Context) : LastCarStore {
    private val prefs = context.applicationContext.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    override fun get(): CarInfo? {
        val id = prefs.getString(KEY_ID, null) ?: return null
        val host = prefs.getString(KEY_HOST, null) ?: return null
        return CarInfo(id, prefs.getString(KEY_NAME, null) ?: "로봇카", host, prefs.getInt(KEY_PORT, DEFAULT_PORT))
    }

    override fun save(car: CarInfo) = prefs.edit {
        putString(KEY_ID, car.id)
        putString(KEY_NAME, car.name)
        putString(KEY_HOST, car.host)
        putInt(KEY_PORT, car.port)
    }

    override fun clear() = prefs.edit { clear() }

    private companion object {
        const val FILE = "last_car"
        const val KEY_ID = "id"
        const val KEY_NAME = "name"
        const val KEY_HOST = "host"
        const val KEY_PORT = "port"
        const val DEFAULT_PORT = 1883
    }
}
