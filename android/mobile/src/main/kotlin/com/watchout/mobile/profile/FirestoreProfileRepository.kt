// Firestore `users/{uid}` 문서에 역할·이름·로봇카 이름과 사진을 저장하는 실제 저장소 (#113).

package com.watchout.mobile.profile

import com.google.firebase.firestore.Blob
import com.google.firebase.firestore.DocumentReference
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.SetOptions
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.tasks.await

/**
 * Firestore `users/{uid}` 문서에 역할, 앱에서 정한 이름, 로봇카 이름·사진(#113)을 저장하는 실제 구현.
 * 보안 규칙으로 본인만 읽고 쓸 수 있고, role 값은 "patient" / "guardian"만 허용한다.
 */
class FirestoreProfileRepository(private val db: FirebaseFirestore) : ProfileRepository {

    private fun userDoc(uid: String): DocumentReference = db.collection("users").document(uid)

    // ── 역할 ──

    override fun observeRole(uid: String): Flow<UserRole?> = callbackFlow {
        val registration = userDoc(uid).addSnapshotListener { snapshot, error ->
            if (error != null) {
                close(error)
                return@addSnapshotListener
            }
            // 문서가 없으면(처음 로그인) getString이 null → 역할 없음
            trySend(UserRole.fromFirestore(snapshot?.getString("role")))
        }
        awaitClose { registration.remove() }
    }

    override suspend fun setRole(uid: String, role: UserRole) {
        // merge: users/{uid} 문서의 다른 필드(이름·로봇카 정보 등)를 지우지 않고 role만 바꾼다
        val data = mapOf("role" to role.firestoreValue, "updatedAt" to FieldValue.serverTimestamp())
        userDoc(uid).set(data, SetOptions.merge()).await()
    }

    // ── 앱 이름 ──

    override fun observeName(uid: String): Flow<String?> = callbackFlow {
        val registration = userDoc(uid).addSnapshotListener { snapshot, error ->
            // 연결이 끊겨 읽을 권한이 없어지면 이름 없이 (예전 이름을 그대로 보여준다)
            trySend(if (error != null) null else snapshot?.getString("name")?.takeIf { it.isNotBlank() })
        }
        awaitClose { registration.remove() }
    }

    override suspend fun setName(uid: String, name: String) {
        val data = mapOf("name" to name, "updatedAt" to FieldValue.serverTimestamp())
        userDoc(uid).set(data, SetOptions.merge()).await()
    }

    // ── 로봇카 이름·사진 ──

    override fun observePet(uid: String): Flow<Pair<String?, ByteArray?>> = callbackFlow {
        val registration = userDoc(uid).addSnapshotListener { snapshot, error ->
            if (error != null) {
                trySend(null to null)
                return@addSnapshotListener
            }
            val name = snapshot?.getString("petName")?.takeIf { it.isNotBlank() }
            val photo = snapshot?.getBlob("petPhoto")?.toBytes()
            trySend(name to photo)
        }
        awaitClose { registration.remove() }
    }

    override suspend fun setPet(uid: String, name: String?, photo: ByteArray?) {
        val data = mutableMapOf<String, Any>("updatedAt" to FieldValue.serverTimestamp())
        name?.let { data["petName"] = it }
        photo?.let { data["petPhoto"] = if (it.isEmpty()) FieldValue.delete() else Blob.fromBytes(it) }
        userDoc(uid).set(data, SetOptions.merge()).await()
    }
}
