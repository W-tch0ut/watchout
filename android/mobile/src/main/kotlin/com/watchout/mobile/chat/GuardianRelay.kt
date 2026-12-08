// 보호자 ↔ 환자 채팅 전달 (#113): 보호자 질문을 Firestore `users/{환자}/guardianChats`에 남기고,
// 환자 폰이 지금 로봇카 상태로 답한다. 보호자는 로봇카를 움직이지 못한다.

package com.watchout.mobile.chat

import android.content.Context
import com.google.firebase.Timestamp
import com.google.firebase.firestore.DocumentSnapshot
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.ListenerRegistration
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarHub
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeoutOrNull
import java.util.Collections
import java.util.Date

/**
 * 보호자 ↔ 환자 채팅 전달 (#113). 보호자는 로봇카와 다른 곳에 있어서, 보호자의 말은 서버를 거쳐 **환자 폰**이 받는다.
 *
 * Firestore `users/{환자}/guardianChats/{id}`: guardianUid, guardianName, text, createdAt (+ 환자 폰이 쓰는 reply, repliedAt)
 * - 보호자: 메시지를 남기고 답을 기다린다 ([ask]). 연결된 보호자만 쓸 수 있다 (보안 규칙).
 * - 환자 폰: 새 메시지를 받으면 지금 로봇카 상태로 답을 쓰고([StatusReport]),
 *   환자 채팅에 "보호자 OO님이 로봇카로 상태를 확인했어요"를 남긴다 ([startInbox]).
 *
 * 보호자는 로봇카를 움직이지 못하고 상태만 묻는다 (환자 곁에 없는 사람이 차를 움직이면 위험하다).
 * 환자 폰 앱이 꺼져 있으면 서버가 data 푸시로 깨운다 (functions wakePatientForGuardianChat → [answerPending]).
 */
object GuardianRelay {
    /** 보호자가 답을 기다리는 최대 시간 */
    private const val WAIT_MS = 20_000L

    /** 이보다 오래된 질문에는 답하지 않는다 */
    private const val FRESH_MS = 2 * 60 * 1000L

    private val db get() = FirebaseFirestore.getInstance()
    private var inbox: ListenerRegistration? = null
    private var inboxUid: String? = null

    // 답장에 넣을 이름. 이름을 바꾸면 [startInbox]가 새 값으로 바꿔 둔다
    @Volatile
    private var patientNameOf: () -> String = { "" }

    @Volatile
    private var petNameOf: () -> String = { PetProfile.DEFAULT_NAME }
    private val handled = Collections.synchronizedSet(mutableSetOf<String>())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private fun chats(patientUid: String) = db.collection("users").document(patientUid).collection("guardianChats")

    // ── 보호자 폰: 묻기 ──

    /** 보호자: 환자 폰에 묻고 답을 기다린다. 답이 없으면 null */
    suspend fun ask(patientUid: String, guardianUid: String, guardianName: String, text: String): String? {
        val doc = chats(patientUid).add(
            mapOf(
                "guardianUid" to guardianUid,
                "guardianName" to guardianName.take(50),
                "text" to text.take(200),
                "createdAt" to FieldValue.serverTimestamp(),
            ),
        ).await()
        return withTimeoutOrNull(WAIT_MS) {
            callbackFlow {
                val reg = doc.addSnapshotListener { snap, _ -> trySend(snap?.getString("reply")) }
                awaitClose { reg.remove() }
            }.filterNotNull().first()
        }
    }

    // ── 환자 폰: 받아서 답하기 ──

    /**
     * 환자 폰: 보호자 메시지를 받기 시작한다 (환자 모드일 때, 앱이 켜져 있는 동안).
     * 이미 같은 계정으로 받는 중이면 이름만 새로 바꾼다. 로그아웃·보호자 모드에서는 [stopInbox].
     */
    fun startInbox(context: Context, patientUid: String, patientName: () -> String, petName: () -> String) {
        patientNameOf = patientName
        petNameOf = petName
        if (inboxUid == patientUid && inbox != null) return
        stopInbox()
        inboxUid = patientUid
        val app = context.applicationContext
        val since = Timestamp(Date(System.currentTimeMillis() - FRESH_MS))
        inbox = chats(patientUid).whereGreaterThan("createdAt", since).addSnapshotListener { snap, _ ->
            snap?.documents.orEmpty().forEach { d ->
                if (d.contains("reply") || !handled.add(d.id)) return@forEach
                scope.launch { runCatching { answer(app, d, patientNameOf(), petNameOf()) }.onFailure { handled.remove(d.id) } }
            }
        }
    }

    /**
     * 앱이 꺼져 있을 때 서버가 깨워서 부른다 (푸시 type "guardian_chat"): 아직 답하지 않은 질문에 답한다.
     */
    suspend fun answerPending(context: Context, patientUid: String, patientName: String, petName: String) {
        val app = context.applicationContext
        val since = Timestamp(Date(System.currentTimeMillis() - FRESH_MS))
        val docs = runCatching { chats(patientUid).whereGreaterThan("createdAt", since).get().await().documents }.getOrDefault(emptyList())
        docs.filter { !it.contains("reply") && handled.add(it.id) }.forEach { d ->
            runCatching { answer(app, d, patientName, petName) }.onFailure { handled.remove(d.id) } // 실패하면 다음에 다시
        }
    }

    /** 답을 쓰고 **서버에 저장될 때까지** 기다린다 (앱이 꺼져 있다 깨어난 경우, 쓰기 전에 다시 잠들지 않게) */
    private suspend fun answer(app: Context, d: DocumentSnapshot, patientName: String, petName: String) {
        val guardianName = d.getString("guardianName").orEmpty().ifBlank { "보호자" }
        val link = CarHub.link.value
        val reply = StatusReport.compose(
            patientName = patientName,
            petName = petName,
            carConnected = link.state == LinkState.CONNECTED,
            carStatus = link.message,
            lastEvent = CarHub.events.value.firstOrNull(),
        )
        d.reference.update(mapOf("reply" to reply, "repliedAt" to FieldValue.serverTimestamp())).await()
        ChatHub.addLog(app, "보호자 ${guardianName}님이 로봇카로 상태를 확인했어요.")
    }

    /** 보호자 메시지 받기를 멈춘다 (로그아웃·보호자 모드) */
    fun stopInbox() {
        inbox?.remove()
        inbox = null
        inboxUid = null
    }
}
