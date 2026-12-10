// 환자 ↔ 보호자 연결을 Firestore에 저장하는 실제 구현 (#50·#78·#138·#217).
// 초대 코드 만들기·쓰기는 서버 함수(createInvite·redeemInvite), 연결 목록 실시간 보기·연결 끊기는 Firestore.
package com.watchout.mobile.link

import com.google.firebase.firestore.DocumentReference
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.functions.FirebaseFunctionsException
import com.watchout.mobile.chat.FirebaseCloudCaller
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.tasks.await

/**
 * Firestore로 환자 ↔ 보호자를 연결하는 실제 구현 (#50).
 *
 * 저장 위치
 * - invites/{6자리 코드}              : patientUid, patientName, guardianId, createdAt  (10분 동안만 유효, 한 번 쓰면 지움)
 * - users/{환자}/links/{보호자 uid}   : guardianId, guardianName, inviteCode, linkedAt  ("이 보호자는 내 알림을 봐도 돼요" 허락증)
 * - users/{보호자}/patients/{환자 uid}: name, linkedAt                                   (보호자가 고른 환자 목록)
 *
 * 초대 코드를 만들고 쓰는 일은 서버 함수가 한다 (#217). 전에는 폰이 invites를 직접 읽고 써서
 * 로그인한 누구나 6자리 코드를 하나씩 맞혀 볼 수 있었다. 이제 폰은 invites와 연결 문서를 만들 수 없고
 * (firebase/firestore.rules), 서버가 틀린 코드를 사용자마다 10분에 5번까지만 받는다.
 * 연결 목록 보기와 연결 끊기는 전처럼 Firestore에서 바로 한다.
 *
 * @param call 서버 함수 부르기 (테스트에서 바꿔 끼울 수 있게)
 */
class FirestoreLinkRepository(
    private val db: FirebaseFirestore,
    private val call: suspend (String, Map<String, Any?>) -> Map<*, *>? = FirebaseCloudCaller()::call,
) : LinkRepository {

    // ── 문서 위치 ──

    private fun link(patientUid: String, guardianUid: String): DocumentReference =
        db.collection("users").document(patientUid).collection("links").document(guardianUid)

    private fun patient(guardianUid: String, patientUid: String): DocumentReference =
        db.collection("users").document(guardianUid).collection("patients").document(patientUid)

    // ── 환자 쪽 ──

    /**
     * 서버 함수 createInvite가 코드를 뽑아 invites에 저장하고 돌려준다.
     * 서버는 내 예전 코드(만료된 것, 같은 보호자 앞으로 만든 것)도 지운다 (#78·#138).
     * [patientUid]는 서버가 로그인 정보에서 직접 읽으므로 보내지 않는다.
     */
    override suspend fun createInvite(patientUid: String, patientName: String, guardianId: String): String {
        val data = callOrThrow(
            "createInvite",
            mapOf("guardianId" to guardianId, "patientName" to patientName),
            LinkError.INVITE_FAILED,
        )
        return codeFrom(data) ?: throw LinkException(LinkError.INVITE_FAILED)
    }

    override fun observeLinkedGuardians(patientUid: String): Flow<List<LinkedGuardian>> = callbackFlow {
        val registration = db.collection("users").document(patientUid).collection("links")
            .addSnapshotListener { snapshot, error ->
                if (error != null) {
                    close(error)
                    return@addSnapshotListener
                }
                val list = snapshot?.documents.orEmpty().map { doc ->
                    LinkedGuardian(
                        guardianUid = doc.id,
                        guardianId = doc.getString("guardianId").orEmpty(),
                        guardianName = doc.getString("guardianName").orEmpty(),
                    )
                }
                trySend(list)
            }
        awaitClose { registration.remove() }
    }

    override suspend fun removeGuardianLink(patientUid: String, guardianUid: String) {
        try {
            link(patientUid, guardianUid).delete().await()
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            throw LinkException(LinkError.UNLINK_FAILED, e)
        }
    }

    // ── 보호자 쪽 ──

    /**
     * 서버 함수 redeemInvite가 한 트랜잭션에서 코드를 검사하고(없음·만료·본인 코드·너무 많이 틀림),
     * 맞으면 links·patients 문서를 만들고 코드를 지운다. [guardianUid]는 서버가 로그인 정보에서 읽는다.
     */
    override suspend fun acceptInvite(code: String, guardianUid: String, guardianName: String): LinkedPatient {
        val data = callOrThrow(
            "redeemInvite",
            mapOf("code" to code, "guardianName" to guardianName),
            LinkError.LINK_FAILED,
        )
        return patientFrom(data) ?: throw LinkException(LinkError.LINK_FAILED)
    }

    override fun observePatients(guardianUid: String): Flow<List<LinkedPatient>> = callbackFlow {
        val registration = db.collection("users").document(guardianUid).collection("patients")
            .orderBy("name")
            .addSnapshotListener { snapshot, error ->
                if (error != null) {
                    close(error)
                    return@addSnapshotListener
                }
                trySend(snapshot?.documents.orEmpty().map { LinkedPatient(it.id, it.getString("name").orEmpty()) })
            }
        awaitClose { registration.remove() }
    }

    override suspend fun leavePatient(guardianUid: String, patientUid: String) {
        val batch = db.batch()
        batch.delete(link(patientUid, guardianUid))
        batch.delete(patient(guardianUid, patientUid))
        try {
            batch.commit().await()
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            throw LinkException(LinkError.UNLINK_FAILED, e)
        }
    }

    // ── 내부 ──

    /** 서버 함수를 부르고, 거절되면 서버가 알려 준 까닭(details.reason)에 맞는 [LinkException]을 던진다 */
    private suspend fun callOrThrow(name: String, request: Map<String, Any?>, fallback: LinkError): Map<*, *>? =
        try {
            call(name, request)
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            val reason = ((e as? FirebaseFunctionsException)?.details as? Map<*, *>)?.get("reason") as? String
            throw LinkException(LinkError.fromServer(reason, fallback), e)
        }

    companion object {
        /** createInvite의 답 { code } → 6자리 코드. 모양이 틀리면 null */
        fun codeFrom(data: Map<*, *>?): String? = (data?.get("code") as? String)?.let(InviteCode::normalize)

        /** redeemInvite의 답 { patientUid, patientName } → 연결된 환자. uid가 없으면 null */
        fun patientFrom(data: Map<*, *>?): LinkedPatient? {
            val uid = (data?.get("patientUid") as? String)?.takeIf { it.isNotEmpty() } ?: return null
            return LinkedPatient(uid = uid, name = (data["patientName"] as? String).orEmpty())
        }
    }
}
