// 보호자 응급 영상(#200)이 쓰는 Firebase 값: 차에 넘길 설정(VideoConfig), Realtime Database 주소 정하기, 서버 함수 이름.
// 흐름·형식은 docs/guardian-video.md가 기준이다.
package com.watchout.mobile.video

import com.google.firebase.FirebaseApp
import com.google.firebase.database.DataSnapshot
import com.google.firebase.database.DatabaseError
import com.google.firebase.database.FirebaseDatabase
import com.google.firebase.database.ValueEventListener

/**
 * 차가 서버에 영상을 올릴 때 쓰는 앱의 Firebase 설정 값 (비밀이 아님, docs/guardian-video.md).
 * 차 코드·파일에 적지 않으려고 토큰과 같이 넘긴다.
 */
data class VideoConfig(val apiKey: String, val bucket: String, val dbUrl: String)

/** 보호자 응급 영상의 Firebase 부분. 안드로이드·Firebase에 기대는 일은 여기와 Firebase 구현 클래스에만 둔다 */
object VideoFirebase {
    // ── 서버 함수 이름 (firebase/functions/video.js) ──
    const val FN_CAR_TOKEN = "carVideoToken"
    const val FN_START_LIVE = "startLiveView"
    const val FN_STOP_LIVE = "stopLiveView"

    /** Realtime Database를 만든 곳 (docs/guardian-video.md "배포" 1번) */
    const val DB_REGION = "asia-southeast1"

    /**
     * Realtime Database 주소. google-services.json에 주소가 있으면 그것, 없으면(DB를 만들기 전에 받은 파일)
     * 프로젝트 id로 기본 주소를 만든다. 둘 다 없으면 null.
     */
    fun dbUrl(configured: String?, projectId: String?): String? = when {
        !configured.isNullOrBlank() -> configured
        !projectId.isNullOrBlank() -> "https://$projectId-default-rtdb.$DB_REGION.firebasedatabase.app"
        else -> null
    }

    /** 앱의 Firebase 설정에서 차에 넘길 값. Firebase가 없거나 값이 모자라면 null */
    fun config(): VideoConfig? {
        val o = runCatching { FirebaseApp.getInstance().options }.getOrNull() ?: return null
        val bucket = o.storageBucket?.takeIf { it.isNotBlank() } ?: return null
        val db = dbUrl(o.databaseUrl, o.projectId) ?: return null
        return VideoConfig(o.apiKey, bucket, db)
    }

    /** Realtime Database. Firebase 설정이 없으면 null */
    fun database(): FirebaseDatabase? = runCatching {
        val o = FirebaseApp.getInstance().options
        val url = dbUrl(o.databaseUrl, o.projectId) ?: return@runCatching null
        FirebaseDatabase.getInstance(url)
    }.getOrNull()

    // ── Realtime Database 위치 ──
    fun requestPath(patientUid: String) = "live/$patientUid/request"
    fun framePath(patientUid: String) = "live/$patientUid/frame"

    /** 보호자 조이스틱 칸 (#205): 보는 보호자가 쓰고 로봇카가 듣는다 */
    fun drivePath(patientUid: String) = "live/$patientUid/drive"
}

/**
 * Firebase 서버 시계로 맞춘 지금 (epoch ms, #258). 보호자 조이스틱 값의 ts에 쓴다.
 * Realtime Database의 `.info/serverTimeOffset`(서버 시각 − 폰 시각 어림)을 처음 부를 때부터 듣는다.
 * 아직 모르면(연결 전) 폰 시계를 그대로 쓴다.
 */
object ServerClock {
    @Volatile private var offsetMs = 0L
    private var listening = false

    fun now(): Long {
        listen()
        return System.currentTimeMillis() + offsetMs
    }

    @Synchronized
    private fun listen() {
        if (listening) return
        val db = VideoFirebase.database() ?: return
        listening = true
        db.getReference(".info/serverTimeOffset").addValueEventListener(object : ValueEventListener {
            override fun onDataChange(snapshot: DataSnapshot) {
                offsetMs = (snapshot.value as? Number)?.toLong() ?: 0L
            }

            override fun onCancelled(error: DatabaseError) = Unit
        })
    }
}
