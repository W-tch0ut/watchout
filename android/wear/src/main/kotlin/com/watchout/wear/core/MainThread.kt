// 화면(메인) 스레드 도움 함수: onMain(다른 스레드에서 WatchState를 바꿀 때)과 isMainThread.
package com.watchout.wear.core

import android.os.Handler
import android.os.Looper

private val mainHandler = Handler(Looper.getMainLooper())

/** [block]을 화면(메인) 스레드로 넘겨 나중에 실행한다. [WatchState]는 이걸로만 바꾼다 (다른 스레드에서 부를 때) */
fun onMain(block: () -> Unit) {
    mainHandler.post(block)
}

/** 지금 화면(메인) 스레드인가 */
internal fun isMainThread(): Boolean = Looper.myLooper() == Looper.getMainLooper()
