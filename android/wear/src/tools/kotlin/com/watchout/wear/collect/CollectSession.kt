// "WatchOut 도구" 앱의 데이터 모으기(#236) 기록 하나: 시작·표시·끝·상태를 한곳에서 맡는다.
// PC(adb 방송 → CollectReceiver)와 워치 화면(CollectDataScreen)이 같은 기록을 같이 본다.
// 실제 센서 쓰기는 ContinuousRecorder, 화면이 꺼져도·앱을 닫아도 계속 돌게 붙잡는 것은 CollectService다.
package com.watchout.wear.collect

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.watchout.gesture.CollectKind
import com.watchout.gesture.CollectStatus
import com.watchout.gesture.WearingHand
import com.watchout.wear.ContinuousRecorder

/**
 * 데이터 모으기 기록 (앱 프로세스에 하나).
 *
 * - [start]: 기록기를 켜고 파일 이름을 바로 정한 뒤 [CollectService]를 포그라운드로 띄운다.
 *   PC가 시작 답에서 파일 이름을 바로 받을 수 있게, 서비스가 뜨기를 기다리지 않고 여기서 먼저 연다.
 *   서비스를 못 띄우면(백그라운드 시작 막힘 등) 기록을 지우고 오류를 돌려준다.
 * - [mark]: 받은 순간의 실제 시각으로 표시 줄을 쓴다.
 * - [stop]: 기록기를 닫고 서비스를 끝낸다. 서비스가 먼저 끝나도(시스템이 멈춤) 여기로 와서 닫는다.
 * - 기록하는 동안은 실제 앱(com.watchout.mobile)의 제스처·낙상 감지를 쉬게 한다 ([RealAppPause]):
 *   시작하면 쉬기(최대 3시간), 끝나면(서비스가 끝나도) 다시 켜기.
 *
 * 값은 Compose 상태라 화면이 저절로 다시 그린다. **메인 스레드에서만** 부른다
 * (방송 받기·서비스·화면 모두 메인 스레드).
 * 센서 원본 파일은 워치 안에만 둔다. PC가 adb로 직접 가져간다 (CLAUDE.md 보안 규칙).
 */
object CollectSession {

    /** 지금 하는 기록 */
    data class Active(
        val kind: CollectKind,
        val hand: WearingHand,
        val fileName: String,
        val startedMs: Long,
        val marks: Int,
    )

    /** 기록 중이면 그 기록, 아니면 null */
    var active by mutableStateOf<Active?>(null)
        private set

    /** 마지막으로 끝난 기록 파일 이름 (앱이 켜진 뒤로) */
    var lastFile by mutableStateOf<String?>(null)
        private set

    private var recorder: ContinuousRecorder? = null

    /** 파일이 쌓이는 곳: `/sdcard/Android/data/com.watchout.mobile.tools/files/sessions/` */
    fun directory(context: Context) = recorder(context).directory

    fun status(): CollectStatus {
        val a = active ?: return CollectStatus(recording = false, lastFile = lastFile)
        return CollectStatus(true, a.kind, a.fileName, a.startedMs, a.marks, lastFile)
    }

    /**
     * 기록을 시작한다. 이미 기록 중이면 아무것도 하지 않는다(지금 기록 그대로).
     * @return 오류 글. 잘 시작했거나 이미 기록 중이면 null
     */
    fun start(context: Context, kind: CollectKind, hand: WearingHand): String? {
        if (active != null) return null
        val rec = recorder(context)
        val file = rec.start(hand, withPpg = false, kind = kind) ?: return "가속도·자이로 센서가 없어요"
        active = Active(kind, hand, file.name, System.currentTimeMillis(), 0)
        val error = CollectService.start(context)
        if (error != null) {
            // 서비스 없이는 화면이 꺼지면 기록이 멈출 수 있어서 기록하지 않는다. 머리 줄만 있는 파일은 지운다
            rec.stop()
            active = null
            file.delete()
        } else {
            RealAppPause.pause(context)
        }
        return error
    }

    /**
     * 표시 줄을 쓴다. 시각은 지금(받은 순간).
     * @return 기록 중이 아니면 false
     */
    fun mark(text: String, epochMs: Long = System.currentTimeMillis()): Boolean {
        val a = active ?: return false
        if (recorder?.mark(epochMs, text) != true) return false
        active = a.copy(marks = a.marks + 1)
        return true
    }

    /** 기록을 끝낸다. 기록 중이 아니면 아무것도 하지 않는다 */
    fun stop(context: Context) {
        val a = active ?: return
        active = null
        recorder?.stop()
        lastFile = a.fileName
        CollectService.stop(context)
        RealAppPause.resume(context)
    }

    private fun recorder(context: Context): ContinuousRecorder =
        recorder ?: ContinuousRecorder(context.applicationContext).also { recorder = it }
}
