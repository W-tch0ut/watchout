// 인터넷이 되는지 확인하는 작은 도움 함수와 오프라인 안내 글 (#113).

package com.watchout.mobile.chat

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities

/** 인터넷이 되는가 (채팅·음성이 서버를 써야 할 때 먼저 본다, #113) */
object Net {
    fun isOnline(context: Context): Boolean {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return true
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    const val OFFLINE = "인터넷 연결을 확인해 주세요."
}
