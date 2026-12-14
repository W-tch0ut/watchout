// 보호자 응급 영상(#200)의 Firebase 쪽: 실시간 영상 서버 함수·프레임 듣기(FirebaseLiveViewApi),
// 출동 영상 다운로드(DispatchDownload, 규칙을 거치는 getFile), 차 토큰 받기(fetchCarVideoToken).
package com.watchout.mobile.video

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import com.google.firebase.database.DataSnapshot
import com.google.firebase.database.DatabaseError
import com.google.firebase.database.ValueEventListener
import com.google.firebase.functions.FirebaseFunctionsException
import com.google.firebase.storage.FirebaseStorage
import com.google.firebase.storage.StorageException
import com.watchout.mobile.chat.FirebaseCloudCaller
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** 서버 함수 carVideoToken({alertId}) → 토큰 (환자 폰, [CarVideoAuth]가 쓴다). 토큰은 로그에 남기지 않는다 */
suspend fun fetchCarVideoToken(alertId: String): String? =
    FirebaseCloudCaller().call(VideoFirebase.FN_CAR_TOKEN, mapOf("alertId" to alertId))?.get("token") as? String

/** 실시간 영상: 서버 함수 startLiveView/stopLiveView + Realtime Database live/{환자}/frame */
object FirebaseLiveViewApi : LiveViewApi {
    override suspend fun start(patientUid: String, alertId: String): Long {
        val data = try {
            FirebaseCloudCaller().call(VideoFirebase.FN_START_LIVE, mapOf("patientUid" to patientUid, "alertId" to alertId))
        } catch (e: FirebaseFunctionsException) {
            throw LiveViewException(e.code.name)
        }
        return (data?.get("until") as? Number)?.toLong() ?: throw LiveViewException(null)
    }

    override suspend fun stop(patientUid: String) {
        FirebaseCloudCaller().call(VideoFirebase.FN_STOP_LIVE, mapOf("patientUid" to patientUid))
    }

    override fun frames(patientUid: String): Flow<LiveFrame?> = callbackFlow {
        val db = VideoFirebase.database() ?: throw LiveViewException(null)
        val ref = db.getReference(VideoFirebase.framePath(patientUid))
        val listener = object : ValueEventListener {
            override fun onDataChange(snapshot: DataSnapshot) {
                trySend(LiveFrame.parse(snapshot.value))
            }

            override fun onCancelled(error: DatabaseError) {
                close(error.toException())
            }
        }
        ref.addValueEventListener(listener)
        awaitClose { ref.removeEventListener(listener) }
    }
}

/** 출동 영상 받기 결과 */
enum class DownloadResult(val message: String) {
    SAVED("다운로드 폴더에 저장했어요"),
    NOT_READY("영상 준비 중이에요 (로봇카가 올리는 중). 잠시 뒤 다시 눌러 주세요"),
    DENIED("볼 수 없는 영상이에요"),
    FAILED("영상을 받지 못했어요. 인터넷 연결을 확인해 주세요"),
}

/** 출동 영상 이름·위치 (순수, PC에서 테스트) */
object DispatchVideo {
    private val STAMP = DateTimeFormatter.ofPattern("yyyyMMdd_HHmm")

    /** Storage 위치 dispatch/{환자 uid}/{알림 id}.mp4 */
    fun storagePath(patientUid: String, alertId: String) = "dispatch/$patientUid/$alertId.mp4"

    /** 내려받을 파일 이름 WatchOut_출동영상_20261209_1403.mp4 (알림 시각, 모르면 [now]) */
    fun fileName(createdAt: Long?, now: Long, zone: ZoneId = ZoneId.systemDefault()): String =
        "WatchOut_출동영상_${STAMP.format(Instant.ofEpochMilli(createdAt ?: now).atZone(zone))}.mp4"
}

/**
 * 출동 영상을 받아 "다운로드"에 저장한다 (보호자 폰).
 *
 * 다운로드 주소(downloadUrl)는 쓰지 않는다 (#258): 그 주소에는 오래 가는 토큰이 붙어 있어
 * 주소만 있으면 누구나 Storage 규칙(연결된 보호자만) 없이 받을 수 있다. 대신 로그인한 채로
 * [com.google.firebase.storage.StorageReference.getFile]로 받아 규칙이 매번 확인하게 한다.
 * 받는 동안 앱 캐시에 임시 파일을 두고, 옮긴 뒤나 실패하면 지운다.
 */
object DispatchDownload {
    suspend fun start(context: Context, patientUid: String, alertId: String, createdAt: Long?): DownloadResult {
        val name = DispatchVideo.fileName(createdAt, System.currentTimeMillis())
        val ref = FirebaseStorage.getInstance().reference.child(DispatchVideo.storagePath(patientUid, alertId))
        val temp = File(context.cacheDir, "dispatch_${System.nanoTime()}.mp4")
        return try {
            ref.getFile(temp).await()
            withContext(Dispatchers.IO) { saveToDownloads(context, temp, name) }
            DownloadResult.SAVED
        } catch (e: CancellationException) {
            throw e
        } catch (e: StorageException) {
            when (e.errorCode) {
                StorageException.ERROR_OBJECT_NOT_FOUND -> DownloadResult.NOT_READY
                StorageException.ERROR_NOT_AUTHORIZED, StorageException.ERROR_NOT_AUTHENTICATED -> DownloadResult.DENIED
                else -> DownloadResult.FAILED
            }
        } catch (e: Exception) {
            DownloadResult.FAILED
        } finally {
            withContext(NonCancellable + Dispatchers.IO) { temp.delete() }
        }
    }

    /** 받은 파일을 "다운로드"로 옮긴다. Android 10+는 공용 다운로드 폴더(권한 없음), 8~9는 이 앱의 다운로드 폴더 */
    private fun saveToDownloads(context: Context, temp: File, name: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = context.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "video/mp4")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: error("no downloads")
            try {
                resolver.openOutputStream(uri)?.use { out -> temp.inputStream().use { it.copyTo(out) } } ?: error("no stream")
                resolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            } catch (e: Exception) {
                resolver.delete(uri, null, null) // 반쯤 쓴 파일을 남기지 않는다
                throw e
            }
        } else {
            // Android 8~9는 공용 폴더에 쓰려면 저장 권한이 필요해서, 이 앱의 다운로드 폴더에 둔다
            val dir = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: error("no downloads dir")
            temp.copyTo(File(dir, name), overwrite = true)
        }
    }
}
