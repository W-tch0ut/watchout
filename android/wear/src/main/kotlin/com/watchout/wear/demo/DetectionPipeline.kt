package com.watchout.wear.demo

import android.content.Context
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Log
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.FallDetector
import com.watchout.gesture.HeightTracker
import com.watchout.gesture.ImpactProbe
import com.watchout.gesture.JoltDetector
import com.watchout.gesture.MotionSegmenter
import com.watchout.gesture.SensorSample
import com.watchout.gesture.WearingHand
import com.watchout.wear.HandPref
import com.watchout.wear.SensorStreamer

/**
 * 감지 서비스의 센서 쪽 ([WatchOutService]). 센서 받기·낙상·"쿵!"·제스처 계산은 전용 스레드에서 한다 (#113).
 * 알아낸 일은 [Listener]로 알리고, 그 호출은 늘 메인 스레드에서 한다.
 *
 * - 낙상 의심([FallDetector]) → [Listener.onFallSuspected]
 * - "쿵!"([JoltDetector]) → 3초 뒤에도 낙상이 아니면 [Listener.onJolt]
 * - 동작 하나가 끝날 때마다 "내 제스처"와 비교([DtwMatcher]) → 맞으면 [Listener.onGesture]
 *
 * [stop] 뒤에는 이미 메인에 넘긴 일도 실행하지 않는다 ([running]으로 막는다).
 */
class DetectionPipeline(
    private val context: Context,
    private val settings: DetectionSettings,
    private val listener: Listener,
) {
    interface Listener {
        /** 낙상 의심 (충격 크기 g) */
        fun onFallSuspected(impactG: Float)

        /** "쿵!" 뒤 3초가 지나도 낙상 처리 중이 아닐 때 */
        fun onJolt(impactG: Float)

        /** 내 제스처를 알아들었을 때 */
        fun onGesture(gesture: CustomGesture)
    }

    private val main = Handler(Looper.getMainLooper())
    private val streamer = SensorStreamer(context)
    private var sensorThread: HandlerThread? = null
    private var sensorHandler: Handler? = null

    /** 감지 중인가. 메인에서 바꾸고, 메인에 넘긴 일이 실행될 때 본다 */
    @Volatile
    var running = false
        private set

    private val segmenter = MotionSegmenter()

    // 기압계로 손목 높이를 보면, 손목에 자유낙하가 없는 실제 넘어짐도 잡을 수 있다 (#45)
    private val height = HeightTracker()
    private val fallDetector = FallDetector(height = height)
    private val joltDetector = JoltDetector(height = height)
    private val impactProbe = ImpactProbe()

    // 아래는 센서 스레드에서만 쓴다
    private var gestures: List<CustomGesture> = emptyList()
    private var gesturesVersion = -1
    private var hand = WearingHand.LEFT
    private var lastHitMs = Long.MIN_VALUE / 2

    /** 감지 시작 (메인 스레드). 찬 손 설정은 이때 한 번 읽는다 */
    fun start() {
        if (running) return
        running = true
        hand = HandPref.get(context)
        height.reset()
        val thread = HandlerThread("watchout-sensors").apply { start() }
        sensorThread = thread
        val h = Handler(thread.looper)
        sensorHandler = h
        streamer.start(onPressure = { t, hPa -> height.onPressure(t, hPa) }, handler = h, onSample = ::onSample)
    }

    /** 감지 멈춤 (메인 스레드). 센서와 스레드를 먼저 멈추고, 그다음 메인에 넘긴 일을 지운다 */
    fun stop() {
        if (running) streamer.stop()
        sensorThread?.quitSafely()
        sensorThread = null
        sensorHandler = null
        running = false
        main.removeCallbacksAndMessages(null)
    }

    /** 메인 스레드로 넘긴다. 그사이 멈췄으면 실행하지 않는다 */
    private fun postMain(block: () -> Unit) {
        main.post { if (running) block() }
    }

    private fun onSample(s: SensorSample) {
        if (settings.fallOn) {
            fallDetector.onSample(s)?.let { g -> postMain { listener.onFallSuspected(g) } }
            // "쿵!" → 로봇카가 하던 일이 없으면 강아지처럼 보러 온다 (#45). 낙상 처리 중이면 그쪽이 맡는다
            // 넘어져서 가만히 있으면 2.5초 뒤 낙상("괜찮으세요?")이 시작되므로, 3초 기다렸다가 그때도 낙상이 아니면 보낸다
            // (같은 넘어짐으로 로봇카에 두 번 요청하지 않게)
            joltDetector.onSample(s)?.let { g ->
                main.postDelayed({ if (running && DemoState.fall == null) listener.onJolt(g) }, CHECK_IN_DELAY_MS)
            }
        }
        // 큰 충격마다 요약(크기·가벼움·높이)을 logcat에 남긴다 (기준값 맞추기용, 원본 값은 남기지 않음)
        // 화면 로그(🚗 화면)에는 개발자 모드일 때만 보여준다
        impactProbe.onSample(s)?.let { sum ->
            // 2.5초 뒤 손목이 얼마나 내려가 있는지도 같이 남긴다 (기압계가 없으면 "높이 ?")
            val at = s.timestampMs
            // 높이는 센서 스레드에서 계산하고(기압 값과 같은 스레드), 화면 로그만 main으로
            sensorHandler?.postDelayed({
                val drop = height.lastMs?.let { height.dropSince(at, it) }
                val line = "$sum 높이↓=" + (drop?.let { "%.2fm".format(it) } ?: "?")
                Log.i("WatchOutImpact", line)
                if (settings.devMode) postMain { DemoState.log("· 충격 $line") }
            }, PROBE_HEIGHT_DELAY_MS)
        }
        if (DemoState.registering || DemoState.fall != null) return
        val frames = segmenter.onSample(s.normalizedFor(hand)) ?: return
        if (gesturesVersion != DemoState.gesturesVersion) {
            gestures = CustomGestureStore(context).load()
            gesturesVersion = DemoState.gesturesVersion
        }
        if (gestures.isEmpty()) return
        // 한 번 알아들으면 잠깐 쉰다. 손짓 하나가 여러 번 잡히거나, 손을 내리는 동작이 또 잡히지 않게
        if (s.timestampMs - lastHitMs < HIT_COOLDOWN_MS) return
        val shape = DtwMatcher.shape(frames)
        // 개발자 모드: 동작마다 가장 가까운 제스처와 거리/기준을 기록해서 기준을 맞출 수 있게 한다
        // 심박 광센서(PPG)가 동작 중 얼마나 변했는지도 같이 남긴다 (배율 맞추기용. "광 -"이면 PPG 값이 안 들어옴)
        if (settings.devMode) {
            val ppg = if (s.ppg.isNaN()) "광 -" else "광 %.1f".format(DtwMatcher.peakPpg(shape))
            DtwMatcher.explain(shape, gestures)?.let {
                Log.i("WatchOutGesture", "$it $ppg")
                postMain { DemoState.log("· $it $ppg") }
            }
        }
        val hit = DtwMatcher.match(shape, gestures) ?: return
        lastHitMs = s.timestampMs
        postMain { listener.onGesture(hit.gesture) }
    }

    companion object {
        private const val HIT_COOLDOWN_MS = 2000L
        private const val CHECK_IN_DELAY_MS = 3000L
        private const val PROBE_HEIGHT_DELAY_MS = 2500L
    }
}
