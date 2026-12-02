package com.watchout.mobile.chat

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Query
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import kotlinx.coroutines.tasks.await

/**
 * 채팅 기록을 계정에 저장한다 (#113): Firestore `users/{uid}/chatMessages/{id}` (본인만 읽고 쓴다).
 * 폰을 바꾸거나 다른 폰에서 로그인해도 최근 대화가 돌아온다. 폰 안에도 계정별 파일로 같이 저장한다([ChatStore]).
 * 한 줄 = 문서 하나: r("u"/"p"), t(글), ts(보낸 시각), c(로봇카 명령), w(워치에서 보냄)
 */
object ChatCloud {
    private const val RESTORE_LIMIT = 500L
    private val db get() = FirebaseFirestore.getInstance()
    private fun col(uid: String) = db.collection("users").document(uid).collection("chatMessages")

    /** 한 줄 올리기. 실패해도(오프라인) 대화는 막지 않는다 — Firestore가 인터넷이 돌아오면 보낸다 */
    fun append(uid: String, m: ChatMessage) {
        runCatching {
            col(uid).add(
                mapOf(
                    "r" to if (m.role == ChatRole.USER) "u" else "p",
                    "t" to m.text.take(MAX_TEXT),
                    "ts" to m.timeMs,
                    "c" to m.commandLabel,
                    "w" to m.fromWatch,
                ),
            )
        }
    }

    /** 최근 대화 (오래된 것부터). 없거나 못 읽으면 빈 목록 */
    suspend fun loadRecent(uid: String): List<ChatMessage> = runCatching {
        col(uid).orderBy("ts", Query.Direction.DESCENDING).limit(RESTORE_LIMIT).get().await().documents.map { d ->
            ChatMessage(
                role = if (d.getString("r") == "u") ChatRole.USER else ChatRole.PET,
                text = d.getString("t").orEmpty(),
                timeMs = d.getLong("ts") ?: 0L,
                commandLabel = d.getString("c"),
                fromWatch = d.getBoolean("w") ?: false,
            )
        }.reversed()
    }.getOrDefault(emptyList())

    /** 계정의 채팅 기록을 모두 지운다 (지우기·계정 초기화) */
    suspend fun clear(uid: String) {
        runCatching {
            while (true) {
                val docs = col(uid).limit(400).get().await().documents
                if (docs.isEmpty()) break
                val batch = db.batch()
                docs.forEach { batch.delete(it.reference) }
                batch.commit().await()
            }
        }
    }

    const val MAX_TEXT = 1000
}

/** 인터넷이 되는가 (채팅·음성이 서버를 써야 할 때 먼저 본다, #113) */
object Net {
    fun isOnline(context: Context): Boolean {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return true
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    const val OFFLINE = "인터넷 연결을 확인해 주세요."
}
