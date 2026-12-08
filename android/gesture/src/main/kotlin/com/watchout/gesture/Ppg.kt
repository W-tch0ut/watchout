// 삼성 HR Raw 센서(심박 광센서, PPG) 값 풀기: float 배열에 비트 그대로 든 정수를 다시 꺼낸다.
// 손가락 동작을 가르는 "내 제스처" 7번째 채널과 연속 기록(ContinuousRecorder)에 쓴다.
package com.watchout.gesture

/**
 * 삼성 "HR Raw Sensor"(com.samsung.sensor.hr_raw) 값 풀기.
 *
 * 이 센서는 **정수 값을 float 배열에 비트 그대로** 넣어 보낸다. 실수로 읽으면 `2.9e-39` 같은 아주 작은 수가 된다.
 * 그래서 비트를 int로 다시 푼다. 팀 워치(SM-R935N)에서는 16채널 중 채널 1~5가 광센서 값이고,
 * `2097152`(2²¹)는 "값 없음" 표시다 (docs/samsung-gesture-collect.md, tools/samsung_gesture_labeler.py).
 */
object Ppg {
    /** 안드로이드 센서 목록에서 찾을 삼성 센서 이름 */
    const val STRING_TYPE = "com.samsung.sensor.hr_raw"
    /** 광센서 값이 든 채널 (팀 워치 SM-R935N 기준) */
    const val CHANNEL = 1

    /** "값 없음" 표시 (2²¹) */
    const val EMPTY = 2_097_152

    /** @return 광센서 값. 값이 없거나 형식이 다르면 null */
    fun decode(values: FloatArray): Float? {
        if (values.size <= CHANNEL) return null
        val v = values[CHANNEL].toRawBits()
        return if (v == EMPTY) null else v.toFloat()
    }
}
