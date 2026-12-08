// 펫 채팅 🎤 녹음기 (#113): 삼성 음성 입력기가 없는 워치에서 짧은 말을 m4a로 녹음해 폰(서버 받아쓰기)으로 보낸다.
// 최대 10초, 보낸 뒤 파일은 바로 지운다 (녹음을 남기지 않는다).
package com.watchout.wear.voice

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import java.io.File

/**
 * 🎤 짧은 말 녹음 (#113). 워치에서 녹음해 폰으로 보내면 폰이 서버 음성 인식으로 글자로 바꾼다. m4a(AAC, 16kHz 모노, 32kbps)로 앱 전용 임시 폴더에 녹음한다.
 * 10초면 약 40KB라 메시지 하나(100KB 한도)로 폰에 보낼 수 있다. 보낸 뒤 파일은 바로 지운다 (녹음을 남기지 않는다).
 */
class VoiceRecorder(context: Context) {
    private val file = File(context.cacheDir, "voice.m4a")
    private val app = context.applicationContext
    private var recorder: MediaRecorder? = null

    /** 녹음 시작. 마이크를 못 쓰면 false */
    fun start(): Boolean {
        stopQuietly()
        file.delete()
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(app) else @Suppress("DEPRECATION") MediaRecorder()
        return try {
            r.setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioSamplingRate(SAMPLE_RATE_HZ)
            r.setAudioChannels(1)
            r.setAudioEncodingBitRate(BIT_RATE)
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
        /** 가장 길게 녹음하는 시간. 10초면 약 40KB라 메시지 하나(100KB 한도)에 들어간다 */
        const val MAX_MS = 10_000

        /** 이보다 작으면 너무 짧은 녹음으로 보고 버린다 */
        private const val MIN_BYTES = 1_000
        private const val SAMPLE_RATE_HZ = 16_000
        private const val BIT_RATE = 32_000
    }
}
