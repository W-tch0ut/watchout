// 로그인한 사람의 푸시 토큰을 등록·갱신·삭제하는 두뇌 (#77). 실패해도 앱이 멈추지 않게 false로만 알린다.
package com.watchout.mobile.push

import kotlinx.coroutines.CancellationException

/**
 * 로그인한 사람의 푸시 주소(토큰)를 등록하고 지우는 "두뇌" (#77).
 *
 * - 로그인하면 [register]: 이 폰의 토큰을 내 계정 아래에 저장한다.
 * - 토큰이 바뀌면 [onNewToken]: FCM이 새 토큰을 주면 다시 저장한다.
 * - 로그아웃 직전에 [unregister]: 토큰을 지운다. 안 지우면 로그아웃한 폰으로 남의 응급 알림이 갈 수 있다.
 *
 * 역할(환자/보호자)과 상관없이 등록한다. 서버는 "그 환자와 연결된 보호자"의 토큰에만 보내므로,
 * 환자로만 쓰는 폰은 푸시를 받지 않는다. 그래서 나중에 앱을 환자용/보호자용으로 나눠도 이 코드는 그대로 쓸 수 있다.
 *
 * 실패해도 앱이 멈추면 안 된다 (푸시는 문자를 돕는 추가 알림). 그래서 오류는 false로만 알린다.
 *
 * @param currentToken 이 폰의 FCM 토큰을 가져오는 함수. 실제로는 FirebaseMessaging, 테스트에서는 가짜
 */
class PushRegistrar(
    private val tokens: PushTokenRepository,
    private val currentToken: suspend () -> String?,
) {
    /** 마지막으로 저장한 (uid, 토큰). 같은 값을 여러 번 저장하지 않으려고 기억한다 */
    private var saved: Pair<String, String>? = null

    /** @return 저장했거나 이미 저장돼 있으면 true */
    suspend fun register(uid: String): Boolean {
        val token = tryOrNull { currentToken() } ?: return false
        if (saved == uid to token) return true
        return save(uid, token)
    }

    /** FCM이 새 토큰을 줬을 때. 로그인하지 않았으면(uid == null) 다음 로그인 때 [register]가 저장한다 */
    suspend fun onNewToken(uid: String?, token: String): Boolean {
        if (uid == null || token.isBlank()) return false
        return save(uid, token)
    }

    /** 로그아웃 직전에 부른다 (로그아웃한 뒤에는 보안 규칙 때문에 지울 수 없다) */
    suspend fun unregister(uid: String): Boolean {
        val token = saved?.takeIf { it.first == uid }?.second ?: tryOrNull { currentToken() } ?: return false
        saved = null
        return tryOrNull { tokens.remove(uid, token) } != null
    }

    private suspend fun save(uid: String, token: String): Boolean {
        tryOrNull { tokens.save(uid, token) } ?: return false
        saved = uid to token
        return true
    }

    private suspend fun <T> tryOrNull(block: suspend () -> T): T? = try {
        block()
    } catch (ce: CancellationException) {
        throw ce
    } catch (e: Exception) {
        null
    }
}
