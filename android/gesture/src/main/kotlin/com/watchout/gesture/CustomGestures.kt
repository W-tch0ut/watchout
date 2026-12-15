// "내 제스처" 한 개의 모양: CustomGesture(등록한 제스처)·CustomMatch(비교 결과).
// 등록·비교 계산은 DtwMatcher.kt (#215에서 나눔).
package com.watchout.gesture

/**
 * 사용자가 직접 등록한 제스처 하나.
 *
 * @property templates 시연한 동작들. 각각 [DtwMatcher.LENGTH]개 프레임 × 7채널(가속도3·자이로3·심박광1)을 한 줄로 편 값.
 *   심박 광센서를 넣기 전에 등록한 제스처는 6채널이다.
 * @property threshold 이 거리 안에 들어와야 이 제스처로 인정한다 (등록할 때 자동으로 정함)
 */
data class CustomGesture(
    val id: String,
    val name: String,
    val command: CarCommand,
    val templates: List<FloatArray>,
    val threshold: Float,
) {
    /** 이 제스처를 비교할 때 심박 광센서도 쓸지 ([DtwMatcher.ppgHelps]). 시연에서 한 번만 계산한다 */
    val usePpg: Boolean by lazy { DtwMatcher.ppgHelps(templates) }
}

data class CustomMatch(val gesture: CustomGesture, val distance: Float)
