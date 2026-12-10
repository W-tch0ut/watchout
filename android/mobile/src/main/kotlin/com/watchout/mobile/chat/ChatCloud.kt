// 펫 채팅 기록을 Firestore `users/{uid}/chatMessages`에 올리고 되살리고 지운다 (#113).
// ChatCloudStore(약속, 시험은 가짜)와 FirestoreChatCloud(실제) (#216).

package com.watchout.mobile.chat

import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Query
import com.watchout.command.ChatMessage
import kotlinx.coroutines.tasks.await

/**
 * 채팅 기록을 계정에 저장하는 곳의 약속 (#113, #216). 실제는 [FirestoreChatCloud], 시험은 가짜.
 * 폰을 바꾸거나 다른 폰에서 로그인해도 최근 대화가 돌아온다. 폰 안에도 계정별 파일로 같이 저장한다([ChatStore]).
 */
interface ChatCloudStore {
    /**
     * 한 줄 올리기. 기다리지 않는다: 오프라인이면 Firestore가 들고 있다가 인터넷이 돌아오면 보낸다.
     * 서버가 거절하면(권한 등) [onFailed]로 알린다.
     */
    fun append(uid: String, m: ChatMessage, onFailed: (Exception) -> Unit)

    /** 최근 대화 (오래된 것부터). 못 읽으면 예외 */
    suspend fun loadRecent(uid: String): List<ChatMessage>

    /** 계정의 채팅 기록을 모두 지운다 (지우기·계정 초기화). 못 지우면 예외 */
    suspend fun clear(uid: String)
}

/**
 * Firestore `users/{uid}/chatMessages/{id}` (본인만 읽고 쓴다).
 * 한 줄 = 문서 하나, 키는 [ChatCodec] (보안 규칙 firebase/firestore.rules와 같아야 한다).
 */
class FirestoreChatCloud(private val db: FirebaseFirestore) : ChatCloudStore {
    private fun col(uid: String) = db.collection("users").document(uid).collection("chatMessages")

    override fun append(uid: String, m: ChatMessage, onFailed: (Exception) -> Unit) {
        try {
            col(uid).add(ChatCodec.toFields(m, maxText = MAX_TEXT)).addOnFailureListener(onFailed)
        } catch (e: Exception) {
            onFailed(e)
        }
    }

    override suspend fun loadRecent(uid: String): List<ChatMessage> =
        col(uid).orderBy("ts", Query.Direction.DESCENDING).limit(RESTORE_LIMIT).get().await().documents
            .map { d -> ChatCodec.fromFields(d::get) }
            .reversed()

    override suspend fun clear(uid: String) {
        while (true) {
            val docs = col(uid).limit(DELETE_BATCH).get().await().documents
            if (docs.isEmpty()) break
            val batch = db.batch()
            docs.forEach { batch.delete(it.reference) }
            batch.commit().await()
        }
    }

    companion object {
        /** 되살릴 최근 줄 수 */
        private const val RESTORE_LIMIT = 500L

        /** 한 줄 글자 수 상한 (보안 규칙과 같게) */
        const val MAX_TEXT = 1000

        /** 지울 때 한 번에 지우는 문서 수 (Firestore 묶음 쓰기 한도 500 안) */
        private const val DELETE_BATCH = 400L
    }
}
