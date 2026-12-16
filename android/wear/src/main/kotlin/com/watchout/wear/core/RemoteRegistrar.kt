// 폰에서 시작한 제스처 등록을 워치에서 진행한다 (폰 버튼 → 워치 카운트다운·녹화 → 모양 저장).
// 단계가 바뀔 때마다 폰에 알리고(WatchLink.MSG_REG_STATE), 화면은 RemoteRegOverlay가 그린다.
package com.watchout.wear.core

import android.content.Context
import android.util.Log
import com.watchout.gesture.CarCommand
import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.GestureQuality
import com.watchout.gesture.MotionMeta
import com.watchout.gesture.RegAction
import com.watchout.gesture.RegPhase
import com.watchout.gesture.RegRequest
import com.watchout.gesture.RegState
import com.watchout.gesture.WatchLink
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 폰에서 시작한 제스처 등록을 워치에서 진행한다.
 *
 * 폰: 이름·명령 고르기 → [RegAction.START] → '시연'을 누를 때마다 [RegAction.RECORD] → [RegAction.SAVE]
 * 워치: 등록 화면을 띄우고(앱이 꺼져 있으면 알림으로), 시연마다 3초 세고(진동) 2.5초 녹화 →
 *       동작 모양을 모아 저장. 단계가 바뀔 때마다 폰에 알린다([WatchLink.MSG_REG_STATE]).
 *
 * 손짓하는 손으로 워치를 누르지 않아도 되도록 버튼은 폰에 있다.
 * 동작 녹화·모양 저장은 센서가 있는 워치에서만 한다 (센서 원본은 폰으로 보내지 않는다).
 */
object RemoteRegistrar {
    /** 시연마다 세는 초 */
    private const val COUNTDOWN_SECONDS = 3

    /** 다른 시연보다 훨씬 약한 시연을 뺐을 때 (워치 혼자 등록 [WatchViewModel]도 같은 말) */
    const val WEAK_MESSAGE = "앞 시연보다 너무 약해요\n같은 크기로 다시 해 주세요"

    /** 끝난 결과(저장·취소)를 화면에 남겨 두는 시간 */
    private const val RESULT_SHOW_MS = 2500L

    /**
     * 폰에서 아무 요청(시연·저장·취소)이 이만큼 없으면 등록을 취소한다 (#259).
     * 폰 앱이 죽거나 연결이 끊기면 센서가 계속 돌고 백그라운드 제스처도 계속 꺼진 채로 남았다
     */
    const val IDLE_TIMEOUT_MS = 2 * 60 * 1000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var capture: GestureCapture? = null
    private val shapes = mutableListOf<FloatArray>()
    private val metas = mutableListOf<MotionMeta?>()
    private var name = ""
    private var command = CarCommand.APPROACH
    private var job: Job? = null
    private var timeoutJob: Job? = null

    // ── 폰 요청 받기 ──

    fun handle(context: Context, req: RegRequest) {
        val app = context.applicationContext
        scope.launch {
            when (req.action) {
                RegAction.START -> start(app, req.name ?: return@launch, req.command ?: return@launch)
                RegAction.RECORD -> {
                    record(app)
                    restartTimeout(app)
                }
                RegAction.SAVE -> save(app)
                RegAction.CANCEL -> finish(app, RegState(RegPhase.CANCELLED, name, shapes.size, message = "취소했어요"))
                RegAction.DELETE -> {
                    CustomGestureStore(app).delete(req.id ?: return@launch)
                    WatchState.gesturesVersion++
                    WatchState.log("🗑 제스처 삭제 (폰)")
                    PhoneLink.publishGestures(app)
                }
            }
        }
    }

    // ── 단계별 처리 (메인 스레드) ──

    private fun start(app: Context, name: String, command: CarCommand) {
        stopSensors()
        this.name = name
        this.command = command
        shapes.clear()
        metas.clear()
        WatchState.setRegistering(this, true) // 등록하는 동안 백그라운드 제스처 인식은 쉰다
        capture = GestureCapture(app).also { it.start() }
        report(app, RegState(RegPhase.READY, name, 0, message = "폰에서 '시연'을 누르세요"))
        Haptics.pulse(app, longArrayOf(0, 120))
        // 앱이 꺼져 있으면 등록 화면을 띄운다 (화면이 꺼져 있어도 켜지게)
        PhoneLink.notify(app, Notifications.ID_REG, "제스처 등록: $name", "워치를 보세요. 폰에서 '시연'을 누르면 시작해요", fullScreen = true)
        restartTimeout(app)
    }

    /** 폰 요청이 올 때마다 [IDLE_TIMEOUT_MS]를 다시 센다. 지나면 등록을 취소한다 (폰에도 취소를 알린다) */
    private fun restartTimeout(app: Context) {
        timeoutJob?.cancel()
        timeoutJob = scope.launch {
            delay(IDLE_TIMEOUT_MS)
            if (capture == null) return@launch
            WatchState.log("⏱ 폰에서 2분 동안 요청이 없어 제스처 등록을 취소했어요")
            finish(app, RegState(RegPhase.CANCELLED, name, shapes.size, message = "폰 응답이 없어 취소했어요"))
        }
    }

    private fun record(app: Context) {
        val capture = capture
        if (capture == null || job?.isActive == true) return
        job = scope.launch {
            for (s in COUNTDOWN_SECONDS downTo 1) {
                report(app, RegState(RegPhase.COUNTDOWN, name, shapes.size, secondsLeft = s))
                Haptics.pulse(app, longArrayOf(0, 40))
                delay(1000)
            }
            report(app, RegState(RegPhase.RECORDING, name, shapes.size, message = "지금!"))
            Haptics.pulse(app, longArrayOf(0, 250)) // "지금!" — 손목으로 느낄 수 있게 길게
            when (val r = capture.record()) {
                is GestureCapture.Result.NoSegment -> {
                    // 왜 안 잡혔는지 숫자로 보여준다 (예: "회전 0.9/1.5 · 가속 1.2/3.0 · 광 900/2400" = 측정/기준)
                    Log.i("WatchOutGesture", "등록 실패: ${r.why}")
                    report(app, RegState(RegPhase.FAILED, name, shapes.size, message = "동작이 안 잡혔어요\n${r.why}"))
                    Haptics.pulse(app, longArrayOf(0, 60, 80, 60))
                }
                is GestureCapture.Result.Shape -> if (DtwMatcher.isWeakDemo(r.shape, shapes)) {
                    // 다른 시연보다 훨씬 약하면 넣지 않는다 (기준 거리가 그 시연에 맞춰 좁아져 실제 손짓이 빠짐)
                    Log.i("WatchOutGesture", "등록: 약한 시연이라 뺌")
                    report(app, RegState(RegPhase.FAILED, name, shapes.size, message = WEAK_MESSAGE))
                    Haptics.pulse(app, longArrayOf(0, 60, 80, 60))
                } else {
                    shapes += r.shape
                    metas += r.meta
                    val note = qualityNote(app, shapes.toList(), metas.toList(), name)
                    report(app, RegState(RegPhase.ADDED, name, shapes.size, message = "${shapes.size}번째 저장 ✓", note = note))
                }
            }
        }
    }

    private suspend fun save(app: Context) {
        if (shapes.size < WatchLink.MIN_SAMPLES || job?.isActive == true) return
        val note = qualityNote(app, shapes.toList(), metas.toList(), name)
        val gesture = DtwMatcher.register("g" + System.currentTimeMillis(), name, command, shapes.toList(), metas.toList())
        CustomGestureStore(app).add(gesture)
        WatchState.gesturesVersion++
        WatchState.log("✋ '$name' 등록 (폰)" + if (note.isEmpty()) "" else " · ${note.replace("\n", " · ")}")
        PhoneLink.publishGestures(app)
        finish(app, RegState(RegPhase.SAVED, name, shapes.size, message = "등록했어요!", note = note))
    }

    /**
     * 등록 품질 몇 줄 ([GestureQuality], #291). 워치 혼자 등록([WatchViewModel])도 쓴다.
     * 같은 이름의 예전 제스처는 다시 등록하는 것일 수 있어 비교에서 뺀다. 계산은 메인 밖에서
     */
    suspend fun qualityNote(app: Context, shapes: List<FloatArray>, metas: List<MotionMeta?>, name: String): String =
        withContext(Dispatchers.Default) {
            val others = CustomGestureStore(app).load().filterNot { it.name == name }
            val screenOnly = app.getSharedPreferences(WatchOutService.PREFS, Context.MODE_PRIVATE)
                .getBoolean(WatchOutService.KEY_GESTURE_SCREEN_ONLY, true)
            val slack = if (screenOnly) DtwMatcher.SCREEN_ON_SLACK else 1f
            val q = GestureQuality.check(shapes, metas, others, slack)
            Log.i("WatchOutGesture", "등록 품질: 예상 ${q.hits}/${q.total} 비슷 ${q.similar} 광흔들림 ${q.ppgNoisy}")
            q.summary
        }

    private fun finish(app: Context, last: RegState) {
        timeoutJob?.cancel()
        job?.cancel()
        stopSensors()
        report(app, last)
        PhoneLink.cancelNotification(app, Notifications.ID_REG)
        // 결과를 잠깐 보여주고 화면에서 내린다
        scope.launch {
            delay(RESULT_SHOW_MS)
            if (WatchState.remoteReg == last) WatchState.remoteReg = null
        }
    }

    // ── 내부 도움 함수 ──

    private fun stopSensors() {
        capture?.stop()
        capture = null
        WatchState.setRegistering(this, false)
    }

    private fun report(app: Context, state: RegState) {
        WatchState.remoteReg = state
        PhoneLink.sendToPhone(app, WatchLink.MSG_REG_STATE, WatchLink.regState(state))
    }
}
