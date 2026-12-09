// 펫 채팅 🎤 녹음기 (#113): 삼성 음성 입력기가 없는 워치에서 짧은 말을 m4a로 녹음해 폰(서버 받아쓰기)으로 보낸다.
// 최대 10초. 녹음 중에만 앱 전용 캐시에 임시 파일이 생기고, 읽은 뒤(실패해도) 바로 지운다 (#215, CLAUDE.md "보안·개인정보").
package com.watchout.wear.voice

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import java.io.File

/**
 * 🎤 짧은 말 녹음 (#113). 워치에서 녹음해 폰으로 보내면 폰이 서버 음성 인식으로 글자로 바꾼다.
 *
 * 왜 임시 파일인가 (#215): 워치 → 폰 메시지 하나는 약 100KB까지라 압축(m4a: AAC, 16kHz 모노, 32kbps, 10초 약 40KB)해야 하는데,
 * 안드로이드 녹음기(MediaRecorder)는 압축 결과를 **파일로만** 쓴다. 그래서 CLAUDE.md "녹음 원본은 파일로 저장하지 않는다"의
 * 좁은 예외로 다음을 지킨다.
 * - 앱 전용 캐시 폴더([DIR]) 안에만, 녹음마다 다른 이름으로 만든다 (다른 앱은 못 읽고, 앱을 지우면 같이 지워진다).
 * - 읽어서 바이트로 넘긴 뒤 **바로 지운다**. 녹음이 실패하거나 취소돼도 지운다 (`finally`).
 * - 앱이 녹음 중에 죽어 남은 파일은 다음 녹음기를 만들 때·녹음을 시작할 때 지운다.
 * - 파일은 어디에도 올리지 않는다. 바이트는 폰을 거쳐 서버 받아쓰기(`transcribe`)로만 간다.
 */
class VoiceRecorder(context: Context) {
    private val app = context.applicationContext
    private val dir = File(app.cacheDir, DIR)
    private var file: File? = null
    private var recorder: MediaRecorder? = null

    init {
        deleteLeftovers()
    }

    /** 녹음 시작. 마이크를 못 쓰면 false */
    fun start(): Boolean {
        stopQuietly()
        deleteLeftovers()
        val out = runCatching {
            dir.mkdirs()
            File.createTempFile("rec_", ".m4a", dir)
        }.getOrNull() ?: return false
        file = out
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(app) else @Suppress("DEPRECATION") MediaRecorder()
        return try {
            r.setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            r.setAudioSamplingRate(SAMPLE_RATE_HZ)
            r.setAudioChannels(1)
            r.setAudioEncodingBitRate(BIT_RATE)
            r.setMaxDuration(MAX_MS)
            r.setOutputFile(out.absolutePath)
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
        val r = recorder ?: return null.also { deleteFile() }
        recorder = null
        return try {
            val ok = runCatching { r.stop() }.isSuccess // 너무 짧게 누르면 stop()이 실패한다
            r.release()
            val f = file
            val bytes = if (ok && f != null && f.exists()) runCatching { f.readBytes() }.getOrNull() else null
            bytes?.takeIf { it.size >= MIN_BYTES }
        } finally {
            deleteFile()
        }
    }

    /** 녹음을 버린다 (화면을 나가거나 취소). 파일도 지운다 */
    fun stopQuietly() {
        recorder?.let { runCatching { it.stop() }; it.release() }
        recorder = null
        deleteFile()
    }

    // ── 내부 도움 함수 ──

    private fun deleteFile() {
        file?.delete()
        file = null
    }

    /** 앱이 녹음 중에 죽어서 남은 임시 파일을 지운다 (지금 녹음 중인 파일은 빼고). 옛 이름(voice.m4a)도 지운다 */
    private fun deleteLeftovers() {
        File(app.cacheDir, OLD_FILE).delete()
        dir.listFiles()?.forEach { if (it != file) it.delete() }
    }

    companion object {
        /** 가장 길게 녹음하는 시간. 10초면 약 40KB라 메시지 하나(100KB 한도)에 들어간다 */
        const val MAX_MS = 10_000

        /** 녹음 임시 파일을 두는 앱 전용 캐시 안 폴더 (이 녹음기만 쓴다) */
        private const val DIR = "voice_tmp"

        /** #215 전에 쓰던 고정 파일 이름 (남아 있으면 지운다) */
        private const val OLD_FILE = "voice.m4a"

        /** 이보다 작으면 너무 짧은 녹음으로 보고 버린다 */
        private const val MIN_BYTES = 1_000
        private const val SAMPLE_RATE_HZ = 16_000
        private const val BIT_RATE = 32_000
    }
}
