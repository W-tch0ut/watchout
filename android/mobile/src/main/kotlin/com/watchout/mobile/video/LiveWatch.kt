// 환자 폰의 "보호자가 보고 있어요" (#200): Realtime Database live/{나}/request를 듣고 띄울지 정한다.
// LiveRequest(값), LiveWatch(띄울 글 정하기·읽기, 순수), LiveWatchObserver(Firebase 듣기).
package com.watchout.mobile.video

import com.google.firebase.database.DataSnapshot
import com.google.firebase.database.DatabaseError
import com.google.firebase.database.FirebaseDatabase
import com.google.firebase.database.ValueEventListener
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.flowOf

/** 보호자가 실시간 영상을 보는 요청. [until]까지 보고, [by]는 보는 보호자 이름 */
data class LiveRequest(val until: Long, val by: String)

/** "보호자가 보고 있어요"를 띄울지 정한다. 안드로이드에 기대지 않아서 PC에서 테스트한다 */
object LiveWatch {
    /** `{until, by}` 칸 값을 읽는다. 형식이 틀리면 null */
    fun parse(value: Any?): LiveRequest? {
        val m = value as? Map<*, *> ?: return null
        val until = (m["until"] as? Number)?.toLong() ?: return null
        return LiveRequest(until, (m["by"] as? String).orEmpty())
    }

    /** 지금 띄울 글. 보는 중이 아니면(요청이 없거나 [LiveRequest.until]이 지났으면) null */
    fun banner(request: LiveRequest?, now: Long): String? {
        if (request == null || request.until <= now) return null
        val who = request.by.ifBlank { "보호자" }
        return "👀 ${who}님이 로봇카 카메라로 보고 있어요"
    }
}

/**
 * 환자 본인의 live/{uid}/request를 듣는다. 읽을 수 없으면(규칙·설정 없음) 아무것도 띄우지 않는다.
 * @param database Realtime Database. 설정이 없으면 null
 */
class LiveWatchObserver(private val database: () -> FirebaseDatabase?) {
    fun observe(patientUid: String): Flow<LiveRequest?> {
        val db = database() ?: return flowOf(null)
        return callbackFlow {
            val ref = db.getReference(VideoFirebase.requestPath(patientUid))
            val listener = object : ValueEventListener {
                override fun onDataChange(snapshot: DataSnapshot) {
                    trySend(LiveWatch.parse(snapshot.value))
                }

                override fun onCancelled(error: DatabaseError) {
                    trySend(null)
                    close() // 읽을 수 없으면 조용히 끝낸다 (앱이 멈추지 않게)
                }
            }
            ref.addValueEventListener(listener)
            awaitClose { ref.removeEventListener(listener) }
        }
    }
}
