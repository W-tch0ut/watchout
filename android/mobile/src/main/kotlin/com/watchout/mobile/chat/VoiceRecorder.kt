// 🎤 짧은 말 녹음 (#113): m4a로 임시 녹음하고, 내용을 꺼낸 뒤 파일은 바로 지운다.
// 녹음마다 새 이름의 파일을 앱 전용 캐시 폴더 하나에 두고, 꺼낸 뒤·실패해도 지우고, 앱 시작·녹음 전에 남은 것도 지운다 (#216).

package com.watchout.mobile.chat

import android.content.Context
import android.media.MediaRecorder
import java.io.File

/**
 * 🎤 짧은 말 녹음 (#113). m4a(AAC, 16kHz 모노, 32kbps)로 앱 전용 캐시의 [DIR] 폴더에 녹음한다.
 * 10초면 약 40KB라 서버로 보내기 가볍다. 녹음은 남기지 않는다 (#216):
 * - 녹음마다 새 이름의 임시 파일 (다른 녹음과 섞이지 않게)
 * - 내용을 꺼내면 바로 지우고, 꺼내다 실패해도 `finally`에서 지운다
 * - 앱이 죽어 남은 파일은 앱 시작([deleteLeftovers])과 다음 녹음 전에 지운다
 */
class VoiceRecorder(context: Context) {
    private val app = context.applicationContext
    private var recorder: MediaRecorder? = null
    private var file: File? = null

    /** 지난번에 부른 뒤 가장 큰 소리 크기 0~1 (음파 그리기용) */
    fun level(): Float = (runCatching { recorder?.maxAmplitude ?: 0 }.getOrDefault(0) / 32767f).coerceIn(0f, 1f)

    /** 녹음 시작. 마이크를 못 쓰면 false */
    fun start(): Boolean {
        stopQuietly()
        deleteLeftovers(app)
        val f = runCatching { File.createTempFile(PREFIX, SUFFIX, dir(app)) }.getOrNull() ?: return false
        file = f
        val r = if (android.os.Build.VERSION.SDK_INT >= 31) MediaRecorder(app) else @Suppress("DEPRECATION") MediaRecorder()
        return try {
            r.setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioSamplingRate(16_000)
            r.setAudioChannels(1)
            r.setAudioEncodingBitRate(32_000)
            r.setMaxDuration(MAX_MS)
            r.setOutputFile(f.absolutePath)
            r.prepare()
            r.start()
            recorder = r
            true
        } catch (_: Exception) {
            r.release()
            deleteFile()
            false
        }
    }

    /** 녹음을 멈추고 내용을 돌려준다. 너무 짧거나 실패하면 null. 파일은 어떤 경우에도 지운다 */
    fun stop(): ByteArray? {
        val r = recorder ?: return null
        recorder = null
        try {
            val ok = runCatching { r.stop() }.isSuccess // 너무 짧게 누르면 stop()이 실패한다
            r.release()
            val f = file
            val bytes = if (ok && f != null && f.exists()) runCatching { f.readBytes() }.getOrNull() else null
            return bytes?.takeIf { it.size >= MIN_BYTES }
        } finally {
            deleteFile()
        }
    }

    fun stopQuietly() {
        recorder?.let {
            runCatching { it.stop() }
            it.release()
        }
        recorder = null
        deleteFile()
    }

    private fun deleteFile() {
        file?.delete()
        file = null
    }

    companion object {
        const val MAX_MS = 10_000
        private const val MIN_BYTES = 1_000

        /** 녹음 임시 파일만 두는 앱 전용 캐시 폴더 */
        private const val DIR = "voice"
        private const val PREFIX = "voice_"
        private const val SUFFIX = ".m4a"

        /** 예전(#216 전) 한 개 이름으로 쓰던 임시 파일 */
        private const val LEGACY_FILE = "voice.m4a"

        private fun dir(context: Context): File = File(context.cacheDir, DIR).apply { mkdirs() }

        /** 남아 있는 녹음 임시 파일을 모두 지운다 (앱 시작·녹음 전). 녹음 중인 파일은 [start]가 그 뒤에 만든다 */
        fun deleteLeftovers(context: Context) {
            val app = context.applicationContext
            File(app.cacheDir, LEGACY_FILE).delete()
            File(app.cacheDir, DIR).listFiles()?.forEach { it.delete() }
        }
    }
}
