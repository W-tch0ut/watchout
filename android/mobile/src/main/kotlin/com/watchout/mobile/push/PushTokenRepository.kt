// 푸시 토큰 저장소 (#77). PushTokenRepository(약속)와 Firestore users/{uid}/pushTokens/{token} 구현.
package com.watchout.mobile.push

import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import kotlinx.coroutines.tasks.await

/**
 * 이 폰의 푸시 주소(FCM 토큰)를 저장하는 곳 (#77).
 *
 * 서버는 응급 알림이 생기면 그 환자와 연결된 보호자들의 토큰으로 푸시를 보낸다.
 * 토큰은 "이 폰의 이 앱"을 가리키는 주소라서, 폰을 바꾸거나 앱을 다시 깔면 새 토큰이 생긴다.
 */
interface PushTokenRepository {
    suspend fun save(uid: String, token: String)

    suspend fun remove(uid: String, token: String)
}

/**
 * Firestore `users/{uid}/pushTokens/{token}` 에 저장한다.
 * 문서 이름을 토큰으로 해서, 같은 폰이 여러 번 저장해도 문서가 하나만 생긴다.
 * 보안 규칙: 본인만 쓰고 지울 수 있다 (`firebase/firestore.rules`). 서버(Cloud Function)는 관리자 권한으로 읽는다.
 */
class FirestorePushTokenRepository(private val db: FirebaseFirestore) : PushTokenRepository {

    private fun doc(uid: String, token: String) =
        db.collection("users").document(uid).collection("pushTokens").document(token)

    override suspend fun save(uid: String, token: String) {
        doc(uid, token).set(
            mapOf(
                "token" to token,
                "platform" to "android",
                "updatedAt" to FieldValue.serverTimestamp(),
            ),
        ).await()
    }

    override suspend fun remove(uid: String, token: String) {
        doc(uid, token).delete().await()
    }
}
