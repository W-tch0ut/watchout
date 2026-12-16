// 환자 폰이 로봇카 명령을 보낼 때마다 보호자가 볼 활동 기록을 남긴다 (#302).
package com.watchout.mobile.activity

import android.util.Log
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/**
 * 로봇카 명령 기록 쓰기. 기다리지 않고 [scope]에서 쓰며, 못 써도(인터넷 없음 등) 명령에는 영향이 없다.
 * Firestore는 인터넷이 끊겨도 폰에 모아 뒀다가 다시 붙으면 올린다.
 *
 * - 로그인하지 않았으면 쓰지 않는다
 * - 잘못 잡힌 제스처가 쏟아져도 서버에 몰리지 않게 1분에 [MAX_PER_MINUTE]개까지만 쓴다 (넘친 것은 폰 🚗 최근 일에만 남음)
 */
class ActivityRecorder(
    private val repo: ActivityRepository,
    private val currentUid: () -> String?,
    private val scope: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val recent = ArrayDeque<Long>()

    /** 한 줄 남긴다. 실제로 쓰러 보냈으면 true (로그인 안 함·너무 많음이면 false) */
    fun record(origin: ActivityOrigin, text: String, ok: Boolean): Boolean {
        val uid = currentUid() ?: return false
        if (!allow()) return false
        val activity = NewActivity(ActivityText.clean(text), origin, ok)
        scope.launch {
            try {
                repo.add(uid, activity)
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                // 글·uid는 남기지 않는다
                runCatching { Log.w(TAG, "활동 기록을 못 남겼어요: ${e.javaClass.simpleName}") }
            }
        }
        return true
    }

    @Synchronized
    private fun allow(): Boolean {
        val now = clock()
        while (recent.isNotEmpty() && now - recent.first() >= WINDOW_MS) recent.removeFirst()
        if (recent.size >= MAX_PER_MINUTE) return false
        recent.addLast(now)
        return true
    }

    companion object {
        const val MAX_PER_MINUTE = 20
        private const val WINDOW_MS = 60_000L
        private const val TAG = "WatchOutActivity"
    }
}
