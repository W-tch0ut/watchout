// 보호자 ↔ 환자 채팅 전달 (#113): 보호자 질문을 Firestore `users/{환자}/guardianChats`에 남기고,
// 환자 폰이 지금 로봇카 상태로 답한다. 보호자는 로봇카를 움직이지 못한다.
// GuardianChatRepository(저장소 약속)·FirestoreGuardianChats(실제)·GuardianRelay(두뇌, PC에서 시험) (#216).

package com.watchout.mobile.chat

import com.google.firebase.Timestamp
import com.google.firebase.firestore.DocumentSnapshot
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withTimeoutOrNull
import java.util.Collections
import java.util.Date

// ── 저장소 ──

/** 보호자가 남긴 질문 하나 (환자 폰이 보는 것) */
data class GuardianQuestion(val id: String, val guardianName: String, val answered: Boolean)

/**
 * 보호자 질문 저장소의 약속 (#216). 실제는 [FirestoreGuardianChats], 시험은 가짜.
 * Firestore `users/{환자}/guardianChats/{id}`: guardianUid, guardianName, text, createdAt (+ 환자 폰이 쓰는 reply, repliedAt)
 */
interface GuardianChatRepository {
    /** 보호자: 질문을 남기고 [waitMs] 안에 온 답. 답이 없으면 null, 남기지 못하면 예외 */
    suspend fun ask(patientUid: String, guardianUid: String, guardianName: String, text: String, waitMs: Long): String?

    /** 환자: [sinceMs] 뒤 질문들을 실시간으로 받는다. 멈추려면 돌려받은 것을 닫는다 */
    fun listen(patientUid: String, sinceMs: Long, onQuestions: (List<GuardianQuestion>) -> Unit): AutoCloseable

    /** 환자: [sinceMs] 뒤 질문들을 한 번 읽는다. 못 읽으면 예외 */
    suspend fun recent(patientUid: String, sinceMs: Long): List<GuardianQuestion>

    /** 환자: 답을 쓰고 **서버에 저장될 때까지** 기다린다. 못 쓰면 예외 */
    suspend fun reply(patientUid: String, questionId: String, reply: String)
}

/** Firestore에 둔다. 보안 규칙(firebase/firestore.rules)이 연결된 보호자만 질문을 남기게 한다 */
class FirestoreGuardianChats(private val db: FirebaseFirestore) : GuardianChatRepository {
    private fun chats(patientUid: String) = db.collection("users").document(patientUid).collection("guardianChats")

    override suspend fun ask(patientUid: String, guardianUid: String, guardianName: String, text: String, waitMs: Long): String? {
        val doc = chats(patientUid).add(
            mapOf(
                "guardianUid" to guardianUid,
                "guardianName" to guardianName.take(50),
                "text" to text.take(200),
                "createdAt" to FieldValue.serverTimestamp(),
            ),
        ).await()
        return withTimeoutOrNull(waitMs) {
            callbackFlow {
                val reg = doc.addSnapshotListener { snap, _ -> trySend(snap?.getString("reply")) }
                awaitClose { reg.remove() }
            }.filterNotNull().first()
        }
    }

    override fun listen(patientUid: String, sinceMs: Long, onQuestions: (List<GuardianQuestion>) -> Unit): AutoCloseable {
        val reg = chats(patientUid).whereGreaterThan("createdAt", Timestamp(Date(sinceMs))).addSnapshotListener { snap, _ ->
            snap?.documents?.let { docs -> onQuestions(docs.map(::question)) }
        }
        return AutoCloseable { reg.remove() }
    }

    override suspend fun recent(patientUid: String, sinceMs: Long): List<GuardianQuestion> =
        chats(patientUid).whereGreaterThan("createdAt", Timestamp(Date(sinceMs))).get().await().documents.map(::question)

    override suspend fun reply(patientUid: String, questionId: String, reply: String) {
        chats(patientUid).document(questionId)
            .update(mapOf("reply" to reply, "repliedAt" to FieldValue.serverTimestamp())).await()
    }

    private fun question(d: DocumentSnapshot) =
        GuardianQuestion(d.id, d.getString("guardianName").orEmpty(), answered = d.contains("reply"))
}

// ── 두뇌 ──

/**
 * 보호자 ↔ 환자 채팅 전달 (#113). 보호자는 로봇카와 다른 곳에 있어서, 보호자의 말은 서버를 거쳐 **환자 폰**이 받는다.
 *
 * - 보호자: 메시지를 남기고 답을 기다린다 ([ask]). 연결된 보호자만 쓸 수 있다 (보안 규칙).
 * - 환자 폰: 새 메시지를 받으면 지금 로봇카 상태로 답을 쓰고([composeReply]),
 *   환자 채팅에 "보호자 OO님이 로봇카로 상태를 확인했어요"를 남긴다 ([startInbox]).
 *
 * 보호자는 로봇카를 움직이지 못하고 상태만 묻는다 (환자 곁에 없는 사람이 차를 움직이면 위험하다).
 * 환자 폰 앱이 꺼져 있으면 서버가 data 푸시로 깨운다 (functions wakePatientForGuardianChat → [answerPending]).
 * 받기를 켜고 끄는 것은 앱 수준의 [com.watchout.mobile.session.AccountSession]이 계정·모드를 보고 정한다 (#216).
 *
 * @param composeReply (환자 이름, 로봇카 이름) → 보호자에게 보낼 상태 답장 ([StatusReport])
 * @param addLog 환자 채팅에 남길 한 줄 ([ChatRoom.addLog])
 */
class GuardianRelay(
    private val repo: GuardianChatRepository,
    private val composeReply: (patientName: String, petName: String) -> String,
    private val addLog: (String) -> Unit,
    private val scope: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
    private val warn: (String) -> Unit = {},
) {
    private val lock = Any()
    private var inbox: AutoCloseable? = null
    private var inboxUid: String? = null

    // 답장에 넣을 이름. [startInbox]가 바꿔 둔다
    @Volatile
    private var patientNameOf: () -> String = { "" }

    @Volatile
    private var petNameOf: () -> String = { PetProfile.DEFAULT_NAME }

    /** 이미 답하기 시작한 질문 (같은 질문에 두 번 답하지 않게). 실패하면 빼서 다음에 다시 */
    private val handled = Collections.synchronizedSet(mutableSetOf<String>())

    // ── 보호자 폰: 묻기 ──

    /** 보호자: 환자 폰에 묻고 답을 기다린다. 답이 없으면 null */
    suspend fun ask(target: RemoteTarget, text: String): String? =
        repo.ask(target.patientUid, target.guardianUid, target.guardianName, text, WAIT_MS)

    // ── 환자 폰: 받아서 답하기 ──

    /**
     * 환자 폰: 보호자 메시지를 받기 시작한다 (환자 모드일 때). 이름은 답할 때마다 다시 읽는다.
     * 이미 같은 계정으로 받는 중이면 이름만 바꾼다. 로그아웃·보호자 모드에서는 [stopInbox].
     */
    fun startInbox(patientUid: String, patientName: () -> String, petName: () -> String) {
        patientNameOf = patientName
        petNameOf = petName
        synchronized(lock) {
            if (inboxUid == patientUid && inbox != null) return
            stopInboxLocked()
            inboxUid = patientUid
            inbox = repo.listen(patientUid, clock() - FRESH_MS) { questions ->
                questions.filter { !it.answered && handled.add(it.id) }.forEach { q ->
                    scope.launch { answerOrRetry(patientUid, q, patientNameOf(), petNameOf()) }
                }
            }
        }
    }

    /** 지금 보호자 메시지를 받고 있는 환자 (없으면 null) */
    val listeningTo: String? get() = synchronized(lock) { inboxUid }

    /**
     * 앱이 꺼져 있을 때 서버가 깨워서 부른다 (푸시 type "guardian_chat"): 아직 답하지 않은 질문에 답한다.
     */
    suspend fun answerPending(patientUid: String, patientName: String, petName: String) {
        val questions = try {
            repo.recent(patientUid, clock() - FRESH_MS)
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            warn("보호자 질문을 읽지 못했어요 (${e.javaClass.simpleName})")
            return
        }
        questions.filter { !it.answered && handled.add(it.id) }.forEach { q -> answerOrRetry(patientUid, q, patientName, petName) }
    }

    /** 답을 쓴다. 실패하면 [handled]에서 빼서 다음 알림·푸시 때 다시 답한다 */
    private suspend fun answerOrRetry(patientUid: String, q: GuardianQuestion, patientName: String, petName: String) {
        try {
            repo.reply(patientUid, q.id, composeReply(patientName, petName))
            addLog("보호자 ${q.guardianName.ifBlank { "보호자" }}님이 로봇카로 상태를 확인했어요.")
        } catch (ce: CancellationException) {
            handled.remove(q.id)
            throw ce
        } catch (e: Exception) {
            handled.remove(q.id)
            warn("보호자에게 답하지 못했어요 (${e.javaClass.simpleName})")
        }
    }

    /** 보호자 메시지 받기를 멈춘다 (로그아웃·보호자 모드) */
    fun stopInbox() = synchronized(lock) { stopInboxLocked() }

    private fun stopInboxLocked() {
        inbox?.let { runCatching { it.close() } }
        inbox = null
        inboxUid = null
    }

    companion object {
        /** 보호자가 답을 기다리는 최대 시간 */
        const val WAIT_MS = 20_000L

        /** 이보다 오래된 질문에는 답하지 않는다 */
        const val FRESH_MS = 2 * 60 * 1000L
    }
}
