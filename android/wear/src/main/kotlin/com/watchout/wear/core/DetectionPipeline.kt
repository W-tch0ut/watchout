// 감지 서비스의 센서 쪽 (전용 스레드, #113). 센서 값마다 낙상 의심(FallDetector), 보러 오기(JoltDetector),
// "괜찮으세요?" 중 손목 두 번 돌리기(WristTwistDetector), 내 제스처 비교(DtwMatcher)를 하고 결과를 메인 스레드로 알린다.
// 개발자 모드에서는 기준값 맞추기용 요약을 logcat에 남긴다 (원본 값은 남기지 않음, #141).
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.hardware.display.DisplayManager
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import android.view.Display
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.GestureQuiet
import com.watchout.gesture.MotionMeta
import com.watchout.gesture.FallDetector
import com.watchout.gesture.FallModelDetector
import com.watchout.gesture.GestureGate
import com.watchout.gesture.HeightTracker
import com.watchout.gesture.ImpactProbe
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.MotionProbe
import com.watchout.gesture.MotionSegmenter
import com.watchout.gesture.ScreenGrace
import com.watchout.gesture.SensorSample
import com.watchout.gesture.WearingHand
import com.watchout.gesture.WristTwistDetector
import com.watchout.wear.HandPref
import com.watchout.wear.SensorStreamer

/**
 * 감지 서비스의 센서 쪽 ([WatchOutService]). 센서 받기·낙상·"쿵!"·제스처 계산은 전용 스레드에서 한다 (#113).
 * 알아낸 일은 [Listener]로 알리고, 그 호출은 늘 메인 스레드에서 한다.
 *
 * - 낙상 의심([FallDetector]) → [Listener.onFallSuspected]
 * - "보러 오기"([JoltDetector]: 충격 뒤 15초 가만히, 또는 기압계로 크게 내려감) → [Listener.onJolt]
 *   (낙상 화면이 떠 있으면 부를지 말지는 낙상 흐름([FallFlow]·FallCoordinator)이 정한다)
 * - "괜찮으세요?"를 묻는 중인지·낙상 화면이 떠 있는지는 [fall]로 본다 (메인 전용 화면 상태를 센서 스레드에서 읽지 않는다, #215)
 * - 동작 하나가 끝날 때마다 "내 제스처"와 비교([DtwMatcher]) → 맞으면 [Listener.onGesture].
 *   [DetectionSettings.gestureScreenOnly]이면 화면이 켜져 있을 때(손목을 들어 화면을 볼 때)만 비교한다.
 *   손목을 까딱하는 손짓에 Wear OS "손목 내리면 화면 끄기"가 걸려 제스처 도중 화면이 꺼지므로, 꺼진 지 3초 안이면 본 것으로 친다([ScreenGrace])
 * - 도구 앱이 데이터를 모으는 동안([DetectionSettings.collectPaused], #236)은 낙상·보러 오기·낙상 모델·내 제스처를
 *   모두 쉰다(센서는 그대로 받고 감지기에 넣지 않음). 일상 손짓이 "이리 와"로, 낙상 시연이 진짜 응급 흐름으로 가지 않게.
 *   다시 켜질 때 감지기를 처음부터 시작한다(쉬는 동안의 충격이 켜진 뒤에 불리지 않게)
 *
 * [stop] 뒤에는 이미 메인에 넘긴 일도 실행하지 않는다 ([running]으로 막는다).
 */
class DetectionPipeline(
    private val context: Context,
    private val settings: DetectionSettings,
    private val fall: FallGate,
    private val listener: Listener,
) {
    interface Listener {
        /** 낙상 의심 (충격 크기 g) */
        fun onFallSuspected(impactG: Float)

        /** 로봇카가 조용히 보러 와야 할 때 */
        fun onJolt(jolt: JoltDetector.Jolt)

        /** 내 제스처를 알아들었을 때 */
        fun onGesture(gesture: CustomGesture)

        /** "괜찮으세요?"를 묻는 동안 손목을 빠르게 두 번 돌렸을 때 (#141) */
        fun onTwistDismiss()
    }

    // ── 상태 ──

    private val main = Handler(Looper.getMainLooper())
    private val streamer = SensorStreamer(context)
    private val power = context.getSystemService(PowerManager::class.java)
    private var sensorThread: HandlerThread? = null
    private var sensorHandler: Handler? = null

    /**
     * 화면을 보고 있는가. 화면 켜짐·꺼짐 방송과 화면(디스플레이) 상태로 바꾸고, 꺼진 뒤 3초는 본 것으로 친다 ([ScreenGrace]).
     * 손목을 들어 막 켠 화면은 잠깐 "반쯤 깬"(도즈 화면 켜짐) 상태라 상호작용(`isInteractive`)이 아니고 켜짐 방송도 늦거나 안 온다.
     * 그래서 디스플레이가 완전히 켜져 있으면(`STATE_ON`) 켜짐으로 본다. 항상 켜진 화면(AOD)은 `STATE_DOZE`라 꺼짐으로 본다.
     * 메인 스레드에서 바꾸고 센서 스레드에서 읽으니 [ScreenGrace]는 잠그고 쓴다.
     */
    private val screen = ScreenGrace()
    private val displays = context.getSystemService(DisplayManager::class.java)
    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, intent: Intent) = updateScreen()
    }
    private val displayListener = object : DisplayManager.DisplayListener {
        override fun onDisplayAdded(displayId: Int) = Unit
        override fun onDisplayRemoved(displayId: Int) = Unit
        override fun onDisplayChanged(displayId: Int) {
            if (displayId == Display.DEFAULT_DISPLAY) updateScreen()
        }
    }

    private fun screenOnNow(): Boolean =
        power.isInteractive || displays?.getDisplay(Display.DEFAULT_DISPLAY)?.state == Display.STATE_ON

    private fun updateScreen() {
        val on = screenOnNow()
        synchronized(screen) { screen.onScreen(on, SystemClock.elapsedRealtime()) }
    }

    /** 화면을 보고 있거나 방금(3초 안) 꺼졌는가 (센서 스레드). 센서 시각과 같은 기기 시간으로 본다 */
    private fun screenSeen(): Boolean = synchronized(screen) { screen.seen(SystemClock.elapsedRealtime()) }

    /** 감지 중인가. 메인에서 바꾸고, 메인에 넘긴 일이 실행될 때 본다 */
    @Volatile
    var running = false
        private set

    // ── 감지기 ──

    private val segmenter = MotionSegmenter()
    // 제스처 문지기 (#44). 학습한 파일(gesture_gate.txt)이 있을 때만. 지금은 점수만 남기고 막지는 않는다
    // (우리 워치 녹화로 학습한 뒤 하루 차 보고 막을지 정한다)
    private val gate: GestureGate? = runCatching { GestureGate.load() }
        .onFailure { Log.e("WatchOutGate", "문지기 모델을 못 읽음", it) }
        .getOrNull()

    // 기압계 손목 높이. "보러 오기"의 큰 변화(0.6m 넘게 내려감)와 충격 요약 로그에만 쓴다 (#141)
    private val height = HeightTracker()
    // 낙상(묻기)은 기압계 높이를 보지 않는다 (#141). 손목 기압계는 가만히 있어도 수십 cm씩 떠돌고 느려서,
    // 타자 치다 팔을 내려놓는 1.8g에도 "0.5m 내려감"이 나와 "괜찮으세요?"가 떴다. 쿠션 낙상에서는 오히려 "올라감"으로 나와 도움이 안 됐다.
    // 그래서 자유낙하 + 충격 + 정지만 본다 (2026-12-04 실측)
    private val fallDetector = FallDetector()
    // 개발자 모드: 반 바퀴마다 축·방향·가장 빠른 회전을 남긴다 (기준 맞추기용)
    private val twist = WristTwistDetector(onHalfTurn = { axis, positive, maxRadS ->
        if (settings.devMode) {
            Log.i("WatchOutTwist", "반 바퀴 축=%s%s 최고 %.1frad/s".format("xyz"[axis], if (positive) "+" else "-", maxRadS))
        }
    })
    private val joltDetector = JoltDetector(height = height)
    // 학습한 낙상 모델 (#163). 충격 2.8초 뒤 점수를 매긴다. 낙상다우면 "보러 오기"와 같은 길로 부른다
    private val fallModel: FallModelDetector? = runCatching { FallModelDetector() }
        .onFailure { Log.e("WatchOutModel", "낙상 모델을 못 읽음", it) }
        .getOrNull()
    private val impactProbe = ImpactProbe()
    private val motionProbe = MotionProbe()

    // 아래는 센서 스레드에서만 쓴다
    private var gestures: List<CustomGesture> = emptyList()
    private var gesturesVersion = -1
    private var hand = WearingHand.LEFT
    private var lastHitMs = Long.MIN_VALUE / 2

    /** 제스처 등록·연습 직후의 손짓 충격으로 "보러 오기"를 부르지 않게 (#325) */
    private val gestureQuiet = GestureQuiet()
    private var wasCollectPaused = false

    /** 제스처를 볼 일이 없어 동작 자르기를 쉬는 중 (#259). 다시 볼 때 자르기를 처음부터 */
    private var segmenterIdle = true

    // ── 시작·멈춤 (메인 스레드) ──

    /** 감지 시작 (메인 스레드). 찬 손 설정은 이때 한 번 읽는다 */
    fun start() {
        if (running) return
        running = true
        hand = HandPref.get(context)
        segmenterIdle = true // 제스처를 볼 때가 되면 matchGesture가 자르기를 새로 시작하고 광센서를 켠다
        height.reset()
        joltDetector.reset()
        fallModel?.reset()
        motionProbe.reset()
        val thread = HandlerThread("watchout-sensors").apply { start() }
        sensorThread = thread
        val h = Handler(thread.looper)
        sensorHandler = h
        updateScreen()
        ScreenEvents.register(context, screenReceiver, Intent.ACTION_SCREEN_ON, Intent.ACTION_SCREEN_OFF)
        displays?.registerDisplayListener(displayListener, main)
        streamer.start(
            onPressure = { t, hPa ->
                height.onPressure(t, hPa)
                if (settings.devMode) motionProbe.onPressure(hPa) // 1초 요약에 높이 변화도 (#141)
            },
            onWorn = { worn ->
                joltDetector.worn = worn
                if (settings.devMode) Log.i("WatchOutJolt", if (worn) "워치 찼음" else "워치 벗음")
            },
            ppg = wantPpg(),
            handler = h,
            onSample = ::onSample,
        )
    }

    /** 감지 멈춤 (메인 스레드). 센서와 스레드를 먼저 멈추고, 그다음 메인에 넘긴 일을 지운다 */
    fun stop() {
        if (running) {
            streamer.stop()
            ScreenEvents.unregister(context, screenReceiver)
            displays?.unregisterDisplayListener(displayListener)
        }
        sensorThread?.quitSafely()
        sensorThread = null
        sensorHandler = null
        running = false
        main.removeCallbacksAndMessages(null)
    }

    /**
     * 심박 광센서는 제스처 모양에만 쓴다(낙상·보러 오기는 안 씀). 그래서 제스처를 실제로 볼 때만 켠다:
     * "화면 볼 때만"인데 화면이 꺼짐(#179, 늘 켜 두면 25Hz로 LED와 CPU를 계속 씀, 2026-12-07 실측),
     * 등록한 제스처가 없음, 등록 중·낙상 흐름 진행 중이면 끈다 (#259, [segmenterIdle]은 [matchGesture]가 정한다)
     */
    private fun wantPpg(): Boolean = !segmenterIdle

    /** 메인 스레드로 넘긴다. 그사이 멈췄으면 실행하지 않는다 */
    private fun postMain(block: () -> Unit) {
        main.post { if (running) block() }
    }

    // ── 센서 값마다 (센서 스레드) ──

    /** 순서: (데이터 모으는 중이면 여기서 끝) → 낙상·보러 오기 → 충격 요약 → 움직임 요약 → 손목 두 번 돌리기 → 내 제스처 */
    private fun onSample(s: SensorSample) {
        if (wantPpg() != streamer.ppgOn) streamer.setPpg(wantPpg())
        if (WatchState.registering) gestureQuiet.onRegistering(s.timestampMs)
        if (collectPaused()) return
        if (settings.fallOn) checkFall(s)
        probeImpact(s)
        // 개발자 모드: 1초마다 움직임 요약을 logcat에 남긴다 ("가만히"·"큰 움직임" 기준 재기, #141). 원본 값은 남기지 않음
        // 껐다 켜면 끊긴 사이를 한 구간으로 묶지 않게 처음부터 다시 센다
        if (settings.devMode) motionProbe.onSample(s)?.let { Log.i("WatchOutMotion", it.toString()) } else motionProbe.reset()
        checkTwist(s)
        matchGesture(s)
    }

    /**
     * 도구 앱이 데이터를 모으는 중인가 (#236). 쉬는 동안은 감지기에 샘플을 넣지 않는다.
     * 쉬기가 끝나면(다시 켜기를 받았거나 끝 시각이 지남) 감지기를 처음부터 다시 시작한다:
     * 쉬기 직전의 충격·동작 반쪽이 켜진 뒤에 낙상·제스처로 잡히지 않게.
     */
    private fun collectPaused(): Boolean {
        val paused = settings.collectPaused()
        if (paused == wasCollectPaused) return paused
        wasCollectPaused = paused
        if (settings.devMode) Log.i("WatchOutCollect", if (paused) "데이터 모으는 중: 감지 쉼" else "데이터 모으기 끝: 감지 다시 켬")
        if (!paused) {
            fallDetector.reset()
            joltDetector.reset()
            fallModel?.reset()
            segmenter.reset()
            twist.reset()
            motionProbe.reset()
        }
        return paused
    }

    /** 낙상 의심과 "보러 오기" */
    private fun checkFall(s: SensorSample) {
        fallDetector.onSample(s)?.let { g -> postMain { listener.onFallSuspected(g) } }
        // "보러 오기" → 로봇카가 강아지처럼 조용히 보러 온다 (#45, #141). 충격 뒤 17초 이상 지나서 나오므로,
        // 같은 넘어짐으로 이미 "괜찮으세요?"(2.5초 뒤 시작)가 떴으면 그쪽이 맡는다 (로봇카에 두 번 요청하지 않게)
        joltDetector.onSample(s)?.let { lookIn(it, s.timestampMs) }
        checkModel(s)
    }

    /**
     * 학습한 낙상 모델 (#163). 1.6g 넘는 충격마다 2.8초 뒤 점수(0~1)를 logcat에 남기고(점수만, 원본 값은 안 남김),
     * 낙상다우면(0.97 이상) 설정이 켜져 있을 때 "보러 오기"를 부른다. 알림·"괜찮으세요?"는 하지 않는다:
     * 우리 워치 녹화에서 일부러 세게 한 일상 동작 충격 6/27도 낙상으로 봤기 때문이다 (2026-12-07)
     */
    private fun checkModel(s: SensorSample) {
        val r = fallModel?.onSample(s.normalizedFor(hand)) ?: return
        val line = "모델 %.2f (%.1fg)%s".format(r.score.score, r.impactG, if (r.flagged) " 낙상 같음" else "")
        Log.i("WatchOutModel", line)
        if (settings.devMode) postMain { WatchState.log("· 🧠 $line") }
        if (r.flagged && settings.fallModelOn) joltDetector.fromModel(s.timestampMs, r.impactG)?.let { lookIn(it, s.timestampMs) }
    }

    /** "보러 오기" → 로봇카가 강아지처럼 조용히 보러 온다. 낙상 처리 중이면 낙상 흐름이 그쪽에 맡긴다 */
    private fun lookIn(jolt: JoltDetector.Jolt, nowMs: Long) {
        // 제스처를 등록·연습하거나 알아들은 지 얼마 안 됐으면 그 손짓의 충격일 수 있어 부르지 않는다 (#325)
        if (!gestureQuiet.allowsCheckIn(nowMs)) {
            if (settings.devMode) Log.i("WatchOutJolt", "보러 오기 안 부름: 제스처 등록·연습 직후 %.1fg".format(jolt.impactG))
            return
        }
        if (settings.devMode) Log.i("WatchOutJolt", "보러 오기 %s %.1fg".format(jolt.reason, jolt.impactG))
        postMain { listener.onJolt(jolt) }
    }

    /**
     * 큰 충격마다 요약(크기·가벼움·높이)을 logcat에 남긴다 (기준값 맞추기용, 원본 값은 남기지 않음).
     * 화면 로그(🚗 화면)에는 개발자 모드일 때만 보여준다
     */
    private fun probeImpact(s: SensorSample) {
        impactProbe.onSample(s)?.let { sum ->
            // 2.5초 뒤 손목이 얼마나 내려가 있는지도 같이 남긴다 (기압계가 없으면 "높이 ?")
            val at = s.timestampMs
            // 높이는 센서 스레드에서 계산하고(기압 값과 같은 스레드), 화면 로그만 main으로
            sensorHandler?.postDelayed({
                val drop = height.lastMs?.let { height.dropSince(at, it) }
                val line = "$sum 높이↓=" + (drop?.let { "%.2fm".format(it) } ?: "?")
                Log.i("WatchOutImpact", line)
                if (settings.devMode) postMain { WatchState.log("· 충격 $line") }
            }, PROBE_HEIGHT_DELAY_MS)
        }
    }

    /** "괜찮으세요?"를 묻는 동안만 손목 두 번 돌리기를 본다 (#141) */
    private fun checkTwist(s: SensorSample) {
        if (fall.asking) {
            if (twist.onSample(s)) {
                if (settings.devMode) Log.i("WatchOutTwist", "두 번 돌리기 완료")
                postMain { listener.onTwistDismiss() }
            }
        } else {
            twist.reset()
        }
    }

    /**
     * 동작 하나가 끝날 때마다 "내 제스처"와 비교한다. 등록 중·낙상 흐름 진행 중에는 쉰다.
     * 배터리 (#259): 등록한 제스처가 없거나, "화면 볼 때만"인데 화면이 꺼져 있으면 동작 자르기([MotionSegmenter])도 하지 않는다.
     * 전에는 50Hz 샘플마다 자르기를 다 해 놓고 마지막에 버렸다. 쉬다가 다시 볼 때는 자르기를 처음부터 시작한다
     * (쉬기 전의 동작 반쪽이 이어 붙지 않게)
     */
    private fun matchGesture(s: SensorSample) {
        if (gesturesVersion != WatchState.gesturesVersion) {
            gestures = CustomGestureStore(context).load()
            gesturesVersion = WatchState.gesturesVersion
        }
        // 손목을 들어 화면을 볼 때만 제스처를 받는다 (삼성 손 제스처처럼). 평소 손짓으로 로봇카를 잘못 부르는 일을 줄인다.
        // 항상 켜진 화면(AOD)은 꺼진 것으로 본다. 손짓 도중 "손목 내리면 화면 끄기"로 꺼져도 3초는 본 것으로 친다
        // (2026-12-15 실물: 켜고 약 1.7초 뒤 꺼져 부르기 손짓이 한 번도 비교되지 않았음)
        val screenGate = settings.gestureScreenOnly && !screenSeen()
        val idle = WatchState.registering || fall.busy || gestures.isEmpty() || screenGate
        if (idle) {
            if (!segmenterIdle && screenGate && settings.devMode) Log.i("WatchOutGesture", "화면 꺼짐: 제스처 비교 안 함")
            segmenterIdle = true
            return
        }
        if (segmenterIdle) {
            segmenter.reset()
            segmenterIdle = false
        }
        val frames = segmenter.onSample(s.normalizedFor(hand)) ?: return
        // 한 번 알아들으면 잠깐 쉰다. 손짓 하나가 여러 번 잡히거나, 손을 내리는 동작이 또 잡히지 않게
        if (s.timestampMs - lastHitMs < HIT_COOLDOWN_MS) return
        gate?.check(frames)?.let { r ->
            Log.i("WatchOutGate", "문지기 %.2f %s".format(r.score, if (r.pass) "통과" else "막을 것"))
        }
        val shape = DtwMatcher.shape(frames)
        val meta = MotionMeta.of(frames) // 시작 자세·길이 (#291)
        // 화면을 볼 때만 비교하면 평소 손짓이 들어올 일이 적어서 기준을 넓힌다 (#141)
        val slack = if (settings.gestureScreenOnly) DtwMatcher.SCREEN_ON_SLACK else 1f
        // 개발자 모드: 동작마다 가장 가까운 제스처와 거리/기준을 기록해서 기준을 맞출 수 있게 한다
        // 심박 광센서(PPG)가 동작 중 얼마나 변했는지도 같이 남긴다 (배율 맞추기용. "광 -"이면 PPG 값이 안 들어옴)
        if (settings.devMode) {
            // 맥박: 가만히 있을 때 0.2초 사이 광센서가 바뀌는 평균 크기(원시 값). 워치마다 광센서 배율을 맞추려고 같이 남긴다
            val ppg = if (s.ppg.isNaN()) "광 -" else "광 %.1f 맥박 %.0f".format(DtwMatcher.peakPpg(shape), segmenter.ppgPulse)
            DtwMatcher.explain(shape, gestures, slack, meta)?.let {
                Log.i("WatchOutGesture", "$it $ppg")
                postMain { WatchState.log("· $it $ppg") }
            }
        }
        val hit = DtwMatcher.match(shape, gestures, slack, meta) ?: return
        lastHitMs = s.timestampMs
        gestureQuiet.onGesture(s.timestampMs)
        postMain { listener.onGesture(hit.gesture) }
    }

    companion object {
        private const val HIT_COOLDOWN_MS = 2000L
        private const val PROBE_HEIGHT_DELAY_MS = 2500L
    }
}
