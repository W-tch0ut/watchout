// 로봇카 활동 기록을 Firestore users/{환자 uid}/activity에 쓰고 읽는 실제 구현 (#302).
package com.watchout.mobile.activity

import com.google.firebase.firestore.CollectionReference
import com.google.firebase.firestore.DocumentSnapshot
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Query
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.tasks.await

/**
 * 보안 규칙(firebase/firestore.rules `isValidActivity`): 환자 본인만 만들고, 필드는 `text`(1~120자)·`origin`·`ok`·`createdAt`(서버 시각)뿐.
 * 받아쓴 말·센서 값은 넣지 않는다 (글은 🚗 최근 일과 같은 명령 이름표뿐).
 */
class FirestoreActivityRepository(private val db: FirebaseFirestore) : ActivityRepository {

    private fun activity(patientUid: String): CollectionReference =
        db.collection("users").document(patientUid).collection("activity")

    override fun observe(patientUid: String, limit: Long): Flow<List<CarActivity>> = callbackFlow {
        val registration = activity(patientUid)
            .orderBy("createdAt", Query.Direction.DESCENDING)
            .limit(limit)
            .addSnapshotListener { snapshot, error ->
                if (error != null) {
                    close(error)
                    return@addSnapshotListener
                }
                trySend(snapshot?.documents.orEmpty().map { it.toActivity() })
            }
        awaitClose { registration.remove() }
    }

    private fun DocumentSnapshot.toActivity(): CarActivity = CarActivity(
        id = id,
        text = getString("text").orEmpty(),
        origin = ActivityOrigin.fromFirestore(getString("origin")),
        ok = getBoolean("ok") ?: false,
        createdAtMillis = getTimestamp("createdAt", DocumentSnapshot.ServerTimestampBehavior.ESTIMATE)?.toDate()?.time,
    )

    override suspend fun add(patientUid: String, activity: NewActivity) {
        val data = mapOf(
            "text" to ActivityText.clean(activity.text),
            "origin" to activity.origin.firestoreValue,
            "ok" to activity.ok,
            "createdAt" to FieldValue.serverTimestamp(),
        )
        activity(patientUid).add(data).await()
    }
}
