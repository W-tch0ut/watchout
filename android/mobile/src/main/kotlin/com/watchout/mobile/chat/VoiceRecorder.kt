// 🎤 짧은 말 녹음 (#113): m4a로 임시 녹음하고, 내용을 꺼낸 뒤 파일은 바로 지운다.

package com.watchout.mobile.chat

import android.content.Context
import android.media.MediaRecorder
import java.io.File

/**
 * 🎤 짧은 말 녹음 (#113). m4a(AAC, 16kHz 모노, 32kbps)로 앱 전용 임시 폴더에 녹음한다.
 * 10초면 약 40KB라 서버로 보내기 가볍다. 보낸 뒤 파일은 바로 지운다 (녹음을 남기지 않는다).
 */
class VoiceRecorder(context: Context) {
    private val file = File(context.cacheDir, "voice.m4a")
    private val app = context.applicationContext
    private var recorder: MediaRecorder? = null

    /** 지난번에 부른 뒤 가장 큰 소리 크기 0~1 (음파 그리기용) */
    fun level(): Float = (runCatching { recorder?.maxAmplitude ?: 0 }.getOrDefault(0) / 32767f).coerceIn(0f, 1f)

    /** 녹음 시작. 마이크를 못 쓰면 false */
    fun start(): Boolean {
        stopQuietly()
        file.delete()
        val r = if (android.os.Build.VERSION.SDK_INT >= 31) MediaRecorder(app) else @Suppress("DEPRECATION") MediaRecorder()
        return try {
            r.setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioSamplingRate(16_000)
            r.setAudioChannels(1)
            r.setAudioEncodingBitRate(32_000)
            r.setMaxDuration(MAX_MS)
            r.setOutputFile(file.absolutePath)
            r.prepare()
            r.start()
            recorder = r
            true
        } catch (_: Exception) {
            r.release()
            false
        }
    }

    /** 녹음을 멈추고 내용을 돌려준다. 너무 짧거나 실패하면 null. 파일은 지운다 */
    fun stop(): ByteArray? {
        val r = recorder ?: return null
        recorder = null
        val ok = runCatching { r.stop() }.isSuccess // 너무 짧게 누르면 stop()이 실패한다
        r.release()
        val bytes = if (ok && file.exists()) file.readBytes() else null
        file.delete()
        return bytes?.takeIf { it.size >= MIN_BYTES }
    }

    fun stopQuietly() {
        recorder?.let { runCatching { it.stop() }; it.release() }
        recorder = null
        file.delete()
    }

    companion object {
        const val MAX_MS = 10_000
        private const val MIN_BYTES = 1_000
    }
}
