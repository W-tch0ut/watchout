// 앱에서 쓰는 내 이름 저장소 (#113): 이름 규칙([NameStore.clean])과 폰 안 저장([PrefsNameStore]).

package com.watchout.mobile.profile

import android.content.Context
import androidx.core.content.edit

/**
 * 앱에서 쓰는 내 이름 (#113). 구글 계정 이름 대신 사용자가 직접 정한다 (처음 로그인할 때, ⚙️ 설정에서 수정).
 * 초대 코드·응급 알림·보호자 화면에 이 이름이 보인다.
 *
 * 폰 안에 계정(uid)마다 저장하고, 서버 프로필(users/{uid}.name)에도 올린다 (연결된 상대가 이 이름으로 보고,
 * 새 폰에서 로그인하면 서버 이름을 먼저 쓴다).
 */
interface NameStore {
    fun get(uid: String): String?
    fun set(uid: String, name: String)

    companion object {
        const val MAX_LENGTH = 20

        /** 앞뒤 공백을 지우고 1~20자면 그 이름, 아니면 null */
        fun clean(raw: String): String? = raw.trim().takeIf { it.isNotEmpty() && it.length <= MAX_LENGTH }
    }
}

class PrefsNameStore(context: Context) : NameStore {
    private val prefs = context.getSharedPreferences("profile_name", Context.MODE_PRIVATE)

    override fun get(uid: String): String? = prefs.getString("name:$uid", null)

    override fun set(uid: String, name: String) = prefs.edit { putString("name:$uid", name) }
}
