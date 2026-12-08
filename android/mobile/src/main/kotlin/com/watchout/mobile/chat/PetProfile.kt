// 로봇카 이름·프로필 사진 (#113): 환자 폰이 정하고(폰·서버·워치에 저장), 보호자 폰은 따라 보여준다.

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
import com.watchout.gesture.WatchLink
import com.watchout.mobile.car.WatchBridge
import com.watchout.mobile.profile.ProfileRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.io.ByteArrayOutputStream
import java.io.File

/**
 * 로봇카 정보 (#113): 이름(기본 "멍멍이")과 프로필 사진. 카카오톡처럼 채팅 말풍선 옆에 보인다.
 *
 * - **환자(본인) 폰**이 정한다: 폰 안에 계정별로 저장 + 서버 프로필(users/{환자}.petName·petPhoto) + 워치.
 * - **보호자 폰**은 연결된 환자의 서버 프로필을 읽어 같은 이름·사진을 보여준다 ([follow]).
 * - 사진은 가운데 정사각형으로 잘라 256px로 줄인다 (서버에는 약 30KB). 워치에는 96px.
 * - 폰 안 저장은 계정(uid)마다 따로다. 다른 계정이 이 폰에 로그인해도 앞 사람의 로봇카가 그 계정 서버로 올라가지 않게.
 */
object PetProfile {
    const val DEFAULT_NAME = "멍멍이"
    const val MAX_NAME = 20
    private const val LEGACY_FILE = "pet_avatar.jpg"
    private const val PREFS = "pet_profile"
    private const val SIZE = 256
    private const val WATCH_SIZE = 96
    private const val JPEG_QUALITY = 80
    private const val PULL_TIMEOUT_MS = 5_000L

    // ── 상태 ──

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var following: Job? = null

    /** 지금 폰에 열린 계정 (null = 로그인 전) */
    @Volatile
    private var accountUid: String? = null

    private val _image = MutableStateFlow<ImageBitmap?>(null)
    val image: StateFlow<ImageBitmap?> = _image.asStateFlow()
    private val _name = MutableStateFlow(DEFAULT_NAME)
    val name: StateFlow<String> = _name.asStateFlow()

    // ── 폰 안 저장 위치 ──

    private fun file(context: Context, uid: String?) =
        File(context.applicationContext.filesDir, if (uid == null) LEGACY_FILE else "pet_avatar_$uid.jpg")
    private fun nameKey(uid: String?) = if (uid == null) "name" else "name:$uid"
    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** 이 계정이 폰에 정해 둔 것이 있는가 */
    private fun hasLocal(context: Context, uid: String?) =
        prefs(context).contains(nameKey(uid)) || file(context, uid).exists()

    // ── 계정 열기 ──

    /**
     * [uid] 계정의 이름·사진을 연다 (앱 시작·로그인). 예전(계정 구분 전) 저장은 처음 연 계정으로 옮긴다.
     */
    fun useAccount(context: Context, uid: String?) {
        if (uid != null && !hasLocal(context, uid) && hasLocal(context, null)) {
            prefs(context).getString(nameKey(null), null)?.let { n -> prefs(context).edit { putString(nameKey(uid), n) } }
            file(context, null).takeIf { it.exists() }?.renameTo(file(context, uid))
            prefs(context).edit { remove(nameKey(null)) }
        }
        accountUid = uid
        val f = file(context, uid)
        _image.value = if (f.exists()) BitmapFactory.decodeFile(f.absolutePath)?.asImageBitmap() else null
        _name.value = prefs(context).getString(nameKey(uid), null) ?: DEFAULT_NAME
    }

    // ── 환자 폰: 바꾸기 · 서버와 맞추기 ──

    /** 환자 폰: 이름 바꾸기 */
    fun setName(context: Context, newName: String, uid: String?, repo: ProfileRepository) {
        val n = newName.trim().take(MAX_NAME).ifEmpty { DEFAULT_NAME }
        prefs(context).edit { putString(nameKey(uid), n) }
        _name.value = n
        publishToWatch(context, n, null)
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = n, photo = null) } } }
    }

    /** 환자 폰: 갤러리에서 고른 사진으로 바꾼다. 실패하면 false */
    fun setPhoto(context: Context, uri: Uri, uid: String?, repo: ProfileRepository): Boolean = runCatching {
        val small = Bitmap.createScaledBitmap(centerSquare(decode(context, uri)), SIZE, SIZE, true)
        val jpeg = ByteArrayOutputStream().also { small.compress(Bitmap.CompressFormat.JPEG, JPEG_QUALITY, it) }.toByteArray()
        file(context, uid).writeBytes(jpeg)
        _image.value = small.asImageBitmap()
        publishToWatch(context, _name.value, small)
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = null, photo = jpeg) } } }
        true
    }.getOrDefault(false)

    /** 환자 폰: 기본 그림으로 */
    fun clearPhoto(context: Context, uid: String?, repo: ProfileRepository) {
        file(context, uid).delete()
        _image.value = null
        publishBytes(context, _name.value, ByteArray(0))
        uid?.let { scope.launch { runCatching { repo.setPet(it, name = null, photo = ByteArray(0)) } } }
    }

    /**
     * 환자 폰(로그인할 때): 이 계정의 이름·사진을 폰과 서버에 맞춘다.
     * 폰에 정해 둔 것이 있으면 서버에 올리고(예전에 정한 것도 보호자가 보게),
     * 없으면(새 폰) 서버에 있는 것을 받아 온다.
     */
    fun syncUp(context: Context, uid: String, repo: ProfileRepository) {
        following?.cancel()
        val app = context.applicationContext
        useAccount(app, uid)
        if (hasLocal(app, uid)) {
            val photo = file(app, uid).takeIf { it.exists() }?.readBytes()
            val n = _name.value
            scope.launch { runCatching { repo.setPet(uid, name = n, photo = photo ?: ByteArray(0)) } }
            return
        }
        scope.launch {
            val (n, photo) = withTimeoutOrNull(PULL_TIMEOUT_MS) { runCatching { repo.observePet(uid).first() }.getOrNull() }
                ?: return@launch
            if (accountUid != uid) return@launch // 그사이 계정이 바뀌었다
            n?.let { prefs(app).edit { putString(nameKey(uid), it) } }
            photo?.takeIf { it.isNotEmpty() }?.let { file(app, uid).writeBytes(it) }
            useAccount(app, uid)
            publishToWatch(app, _name.value, null)
        }
    }

    // ── 보호자 폰: 따라 보기 ──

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

    // ── 사진 다루기 · 워치로 보내기 ──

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

    /** 워치에 이름·사진을 보낸다. [b]가 null이면 저장된 사진 파일을 쓴다 */
    private fun publishToWatch(context: Context, name: String, b: Bitmap?) {
        val bytes = if (b == null) {
            file(context, accountUid).takeIf { it.exists() }?.let { f ->
                BitmapFactory.decodeFile(f.absolutePath)?.let { toWatchJpeg(it) }
            } ?: ByteArray(0)
        } else {
            toWatchJpeg(b)
        }
        publishBytes(context, name, bytes)
    }

    private fun toWatchJpeg(b: Bitmap): ByteArray = ByteArrayOutputStream().also {
        Bitmap.createScaledBitmap(b, WATCH_SIZE, WATCH_SIZE, true).compress(Bitmap.CompressFormat.JPEG, JPEG_QUALITY, it)
    }.toByteArray()

    private fun publishBytes(context: Context, name: String, bytes: ByteArray) =
        WatchBridge.putData(context, WatchLink.PATH_PET_AVATAR) {
            putByteArray(WatchLink.KEY_IMAGE, bytes) // 빈 배열 = 기본 그림
            putString(WatchLink.KEY_NAME, name)
            putLong("ts", System.currentTimeMillis())
        }
}
