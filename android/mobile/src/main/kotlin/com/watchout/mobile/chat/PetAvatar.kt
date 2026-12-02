package com.watchout.mobile.chat

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.core.content.edit
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.watchout.gesture.WatchLink
import com.watchout.mobile.profile.ProfileRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.io.ByteArrayOutputStream
import java.io.File

/**
 * 로봇카 정보 (#113): 이름(기본 "멍멍이")과 프로필 사진. 카카오톡처럼 채팅 말풍선 옆에 보인다.
 *
 * - **환자(본인) 폰**이 정한다: 폰 안에 저장 + 서버 프로필(users/{환자}.petName·petPhoto) + 워치.
 * - **보호자 폰**은 연결된 환자의 서버 프로필을 읽어 같은 이름·사진을 보여준다 ([follow]).
 * - 사진은 가운데 정사각형으로 잘라 256px로 줄인다 (서버에는 약 30KB). 워치에는 96px.
 */
object PetProfile {
    const val DEFAULT_NAME = "멍멍이"
    private const val FILE = "pet_avatar.jpg"
    private const val PREFS = "pet_profile"
    private const val SIZE = 256
    private const val WATCH_SIZE = 96
    const val MAX_NAME = 20

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var following: Job? = null

    private val _image = MutableStateFlow<ImageBitmap?>(null)
    val image: StateFlow<ImageBitmap?> = _image.asStateFlow()
    private val _name = MutableStateFlow(DEFAULT_NAME)
    val name: StateFlow<String> = _name.asStateFlow()

    private fun file(context: Context) = File(context.applicationContext.filesDir, FILE)
    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** 폰에 저장한 것을 읽는다 (환자 폰) */
    fun load(context: Context) {
        val f = file(context)
        _image.value = if (f.exists()) BitmapFactory.decodeFile(f.absolutePath)?.asImageBitmap() else null
        _name.value = prefs(context).getString("name", null) ?: DEFAULT_NAME
    }

    /** 환자 폰: 이름 바꾸기 */
    fun setName(context: Context, newName: String, uid: String?, repo: ProfileRepository) {
        val n = newName.trim().take(MAX_NAME).ifEmpty { DEFAULT_NAME }
        prefs(context).edit { putString("name", n) }
        _name.value = n
        publishToWatch(context, n, null)
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = n, photo = null) } } }
    }

    /** 환자 폰: 갤러리에서 고른 사진으로 바꾼다. 실패하면 false */
    fun setPhoto(context: Context, uri: Uri, uid: String?, repo: ProfileRepository): Boolean = runCatching {
        val small = Bitmap.createScaledBitmap(centerSquare(decode(context, uri)), SIZE, SIZE, true)
        val jpeg = ByteArrayOutputStream().also { small.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
        file(context).writeBytes(jpeg)
        _image.value = small.asImageBitmap()
        publishToWatch(context, _name.value, small)
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = null, photo = jpeg) } } }
        true
    }.getOrDefault(false)

    /** 환자 폰: 기본 그림으로 */
    fun clearPhoto(context: Context, uid: String?, repo: ProfileRepository) {
        file(context).delete()
        _image.value = null
        publishBytes(context, _name.value, ByteArray(0))
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = null, photo = ByteArray(0)) } } }
    }

    /** 환자 폰: 폰에 저장된 이름·사진을 서버 프로필에 올린다 (예전에 정한 것도 보호자가 보게) */
    fun syncUp(context: Context, uid: String, repo: ProfileRepository) {
        following?.cancel()
        load(context)
        val photo = file(context).takeIf { it.exists() }?.readBytes()
        val n = _name.value
        scope.launch { runCatching { repo.setPet(uid, name = n, photo = photo ?: ByteArray(0)) } }
    }

    /** 보호자 폰: 연결된 환자의 로봇카 이름·사진을 따라 보여준다 */
    fun follow(patientUid: String?, repo: ProfileRepository) {
        following?.cancel()
        if (patientUid == null) {
            _name.value = DEFAULT_NAME
            _image.value = null
            return
        }
        following = scope.launch {
            repo.observePet(patientUid).collect { (n, photo) ->
                _name.value = n ?: DEFAULT_NAME
                _image.value = photo?.takeIf { it.isNotEmpty() }?.let { BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap() }
            }
        }
    }

    private fun decode(context: Context, uri: Uri): Bitmap =
        if (Build.VERSION.SDK_INT >= 28) {
            ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { d, _, _ ->
                d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                d.setTargetSampleSize(2)
            }
        } else {
            context.contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it) } ?: error("사진을 열 수 없어요")
        }

    private fun centerSquare(b: Bitmap): Bitmap {
        val side = minOf(b.width, b.height)
        return Bitmap.createBitmap(b, (b.width - side) / 2, (b.height - side) / 2, side, side)
    }

    private fun publishToWatch(context: Context, name: String, b: Bitmap?) {
        val bytes = if (b == null) {
            file(context).takeIf { it.exists() }?.let { f ->
                BitmapFactory.decodeFile(f.absolutePath)?.let { toWatchJpeg(it) }
            } ?: ByteArray(0)
        } else {
            toWatchJpeg(b)
        }
        publishBytes(context, name, bytes)
    }

    private fun toWatchJpeg(b: Bitmap): ByteArray = ByteArrayOutputStream().also {
        Bitmap.createScaledBitmap(b, WATCH_SIZE, WATCH_SIZE, true).compress(Bitmap.CompressFormat.JPEG, 80, it)
    }.toByteArray()

    private fun publishBytes(context: Context, name: String, bytes: ByteArray) {
        val request = PutDataMapRequest.create(WatchLink.PATH_PET_AVATAR).apply {
            dataMap.putByteArray(WatchLink.KEY_IMAGE, bytes) // 빈 배열 = 기본 그림
            dataMap.putString(WatchLink.KEY_NAME, name)
            dataMap.putLong("ts", System.currentTimeMillis())
        }.asPutDataRequest().setUrgent()
        Wearable.getDataClient(context.applicationContext).putDataItem(request)
    }
}
