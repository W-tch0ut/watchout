// 환자 폰의 "보호자가 보고 있어요" (#200): Realtime Database live/{나}/request를 듣고 띄울지 정한다.
// LiveRequest(값), LiveWatch(띄울 글 정하기·읽기, 순수), LiveWatchObserver(Firebase 듣기).
package com.watchout.mobile.video

import com.google.firebase.database.DataSnapshot
import com.google.firebase.database.DatabaseError
import com.google.firebase.database.FirebaseDatabase
import com.google.firebase.database.ValueEventListener
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.emitAll
import kotlinx.coroutines.flow.flow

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
 * 환자 본인의 live/{uid}/request를 듣는다. 읽을 수 없으면(규칙·설정 없음, 끊김) 그동안은 아무것도 띄우지 않고
 * [retryMs] 뒤 다시 듣는다. 전에는 한 번 거절되면 듣기를 끝내서, 앱이 켜진 뒤에 서버가 준비되면 띠가 영영 안 떴다
 * (2026-12-09 실기기: 앱을 켠 뒤 Realtime Database를 만들었음).
 * @param database Realtime Database. 설정이 없으면 null
 */
class LiveWatchObserver(
    private val database: () -> FirebaseDatabase?,
    private val retryMs: Long = RETRY_MS,
) {
    fun observe(patientUid: String): Flow<LiveRequest?> = flow {
        while (true) {
            val db = database()
            if (db != null) emitAll(listenOnce(db, patientUid)) // 거절·끊김이면 끝난다 → 잠시 뒤 다시
            emit(null)
            delay(retryMs)
        }
    }

    private fun listenOnce(db: FirebaseDatabase, patientUid: String): Flow<LiveRequest?> = callbackFlow {
        val ref = db.getReference(VideoFirebase.requestPath(patientUid))
        val listener = object : ValueEventListener {
            override fun onDataChange(snapshot: DataSnapshot) {
                trySend(LiveWatch.parse(snapshot.value))
            }

            override fun onCancelled(error: DatabaseError) {
                close() // 읽을 수 없다 → observe가 잠시 뒤 다시 듣는다 (앱이 멈추지 않게)
            }
        }
        ref.addValueEventListener(listener)
        awaitClose { ref.removeEventListener(listener) }
    }

    companion object {
        /** 읽기가 거절되거나 끊겼을 때 다시 듣기까지 */
        const val RETRY_MS = 30_000L
    }
}
