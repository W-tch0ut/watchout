// 로봇카 MQTT 아이디·비밀번호 (#189, 차 쪽은 #135): 값, 입력 검사, 차마다 저장하는 곳.
package com.watchout.mobile.car

import android.content.Context

/**
 * 로봇카 MQTT 브로커에 접속할 아이디·비밀번호 (#189).
 *
 * 차에 비밀번호가 걸려 있지 않으면 쓰지 않는다 (지금 차는 비밀번호 없음, #135에서 켤 수 있게 준비).
 * 비밀번호가 로그·화면 기록에 찍히지 않게 [toString]에서 가린다.
 */
data class CarLogin(val user: String, val password: String) {
    override fun toString(): String = "CarLogin(user=$user, password=***)"

    companion object {
        /** MQTT 표준의 아이디·비밀번호 최대 길이보다 훨씬 짧게, 사람이 치는 길이로 막는다 */
        const val MAX_LENGTH = 64

        /**
         * 입력 검사. 문제없으면 null, 있으면 화면에 보일 말.
         * 둘 다 있어야 한다 (#135: 차 쪽도 아이디만 있고 비밀번호가 없는 설정은 잘못으로 본다).
         */
        fun validate(user: String, password: String): String? = when {
            user.isBlank() -> "아이디를 입력해 주세요"
            password.isEmpty() -> "비밀번호를 입력해 주세요"
            user.trim().length > MAX_LENGTH || password.length > MAX_LENGTH -> "${MAX_LENGTH}자 안으로 입력해 주세요"
            else -> null
        }

        /**
         * 브로커가 아이디·비밀번호 때문에 접속을 거절했나 (Paho `MqttException.reasonCode`).
         * 4 = 아이디·비밀번호가 틀림, 5 = 권한 없음 (비밀번호 없이 접속했는데 차가 비밀번호를 요구할 때도 5).
         */
        fun isAuthFailure(reasonCode: Int): Boolean =
            reasonCode == REASON_BAD_LOGIN || reasonCode == REASON_NOT_AUTHORIZED

        private const val REASON_BAD_LOGIN = 4
        private const val REASON_NOT_AUTHORIZED = 5
    }
}

/** 차마다(차 id) 아이디·비밀번호를 기억하는 곳. 실제는 [PrefsCarLoginStore], 테스트는 가짜 */
interface CarLoginStore {
    fun get(carId: String): CarLogin?
    fun save(carId: String, login: CarLogin)
    fun clear(carId: String)
}

/**
 * 앱 전용 저장소(SharedPreferences)에 둔다. 다른 앱은 읽을 수 없고, 앱 백업·기기 이전에서도 빠진다
 * (`allowBackup="false"`). 앱의 백업 파일(설정 → 💾 백업)에도 넣지 않는다: 차 비밀번호는 차에서 다시 받으면 된다.
 */
class PrefsCarLoginStore(context: Context) : CarLoginStore {
    private val prefs = context.applicationContext.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    override fun get(carId: String): CarLogin? {
        val user = prefs.getString(userKey(carId), null) ?: return null
        val password = prefs.getString(passwordKey(carId), null) ?: return null
        return CarLogin(user, password)
    }

    override fun save(carId: String, login: CarLogin) {
        prefs.edit().putString(userKey(carId), login.user).putString(passwordKey(carId), login.password).apply()
    }

    override fun clear(carId: String) {
        prefs.edit().remove(userKey(carId)).remove(passwordKey(carId)).apply()
    }

    private fun userKey(carId: String) = "$carId/user"
    private fun passwordKey(carId: String) = "$carId/password"

    private companion object {
        const val FILE = "car_login"
    }
}
