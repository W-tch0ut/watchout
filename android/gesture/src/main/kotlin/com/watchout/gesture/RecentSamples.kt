// 최근 몇 초 센서 값만 메모리에 들고 있는 작은 버퍼.
// 제스처 등록 때 카운트다운 동안의 값을 DtwMatcher.extractSegment의 warmup으로 넘긴다. 저장하지 않는다.
package com.watchout.gesture

/**
 * 최근 [keepMs] 동안의 센서 값만 보관한다. 제스처 등록 때 "지금!" 직전(카운트다운 동안) 값을
 * [DtwMatcher.extractSegment]의 warmup으로 넘기려고 쓴다. 메모리 안에서만 쓰고 저장하지 않는다.
 */
class RecentSamples(private val keepMs: Long = 3_000) {
    private val samples = ArrayDeque<SensorSample>()

    fun add(s: SensorSample) {
        samples.addLast(s)
        while (samples.isNotEmpty() && s.timestampMs - samples.first().timestampMs > keepMs) samples.removeFirst()
    }

    fun snapshot(): List<SensorSample> = samples.toList()

    fun clear() = samples.clear()
}
