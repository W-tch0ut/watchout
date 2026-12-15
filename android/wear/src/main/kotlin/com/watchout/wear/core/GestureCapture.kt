// 내 제스처 등록의 시연 녹화 한 번: 센서 켜기 → 2.5초 녹화 → 동작 구간 찾기 → 모양(템플릿) 만들기.
// 워치 혼자 등록(WatchViewModel)과 폰에서 시작한 등록(RemoteRegistrar)이 함께 쓴다.
package com.watchout.wear.core

import android.content.Context
import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.MotionMeta
import com.watchout.gesture.RecentSamples
import com.watchout.gesture.SensorSample
import com.watchout.wear.HandPref
import com.watchout.wear.SensorStreamer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/**
 * 내 제스처 등록의 시연 녹화 (워치 혼자 등록 [WatchViewModel], 폰에서 시작한 등록 [RemoteRegistrar]가 함께 쓴다).
 * 카운트다운·진동·화면 표시는 부르는 쪽이 하고, 여기서는 센서 켜기와 2.5초 녹화 → 동작 모양 만들기만 한다.
 * 메인 스레드에서 쓴다 (센서 값도 메인으로 받는다).
 */
class GestureCapture(private val context: Context) {

    /** 녹화 한 번의 결과 */
    sealed interface Result {
        /** 동작을 찾아 모양으로 만들었다. [meta]는 시작 자세·길이 (#291, 중력을 모르면 null) */
        class Shape(val shape: FloatArray, val meta: MotionMeta?) : Result

        /** 동작이 안 잡혔다. [why]는 측정/기준 숫자 (예: "회전 0.9/1.5 · 가속 1.2/3.0 · 광 900/2400") */
        class NoSegment(val why: String) : Result
    }

    private val streamer = SensorStreamer(context)
    private var buffer: MutableList<SensorSample>? = null
    private val recent = RecentSamples()

    /** 센서를 켠다. 녹화 전(카운트다운 동안) 값도 [recent]에 모아 둔다 */
    fun start() {
        recent.clear()
        streamer.start { s ->
            recent.add(s)
            buffer?.add(s)
        }
    }

    fun stop() {
        buffer = null
        streamer.stop()
    }

    /** "지금!" 바로 뒤에 부른다. 2.5초 녹화하고 동작 구간을 찾아 모양으로 만든다 */
    suspend fun record(): Result {
        val warmup = recent.snapshot() // 카운트다운 동안 값: 맥박 크기를 미리 잰다
        val samples = mutableListOf<SensorSample>().also { buffer = it }
        delay(RECORD_MS)
        buffer = null
        val segment = withContext(Dispatchers.Default) {
            DtwMatcher.extractSegment(samples.toList(), HandPref.get(context), warmup)
        }
        if (segment != null) return Result.Shape(DtwMatcher.shape(segment), MotionMeta.of(segment))
        val why = withContext(Dispatchers.Default) { DtwMatcher.whyNoSegment(samples.toList(), HandPref.get(context), warmup) }
        return Result.NoSegment(why)
    }

    companion object {
        const val RECORD_MS = 2500L
    }
}
