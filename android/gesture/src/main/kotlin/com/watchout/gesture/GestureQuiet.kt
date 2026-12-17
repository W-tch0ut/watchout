// 제스처를 등록·연습하거나 알아들은 직후에는 "보러 오기"(조용히 로봇카 부르기)를 쉬게 하는 판단 (#325).
// 2026-12-17 실물: 등록 연습의 세게 한 손짓(2.8g·4.3g)이 충격으로 잡히고, 팔을 내리고 가만히 서 있자 보러 오기가 나갔다.
package com.watchout.gesture

/**
 * "보러 오기"를 지금 불러도 되나.
 *
 * 보러 오기(`JoltDetector`)는 충격 뒤 약 17초(2초 + 15초 가만히) 지나서 나온다. 그래서 등록 중이거나 제스처를 알아들은 때부터
 * [quietMs] 안이면 그 충격은 손짓일 가능성이 커서 부르지 않는다. "괜찮으세요?"를 묻는 진짜 낙상 감지(`FallDetector`)는
 * 이것과 상관없이 늘 본다(사용자가 취소할 수 있으니).
 *
 * 시간은 센서 샘플과 같은 기기 시간(ms)으로 준다.
 */
class GestureQuiet(private val quietMs: Long = QUIET_MS) {
    init {
        require(quietMs >= 0) { "quietMs는 0 이상" }
    }

    private var lastMs = Long.MIN_VALUE / 2

    /** 제스처를 등록하는 중이다 (샘플마다 불러도 된다) */
    fun onRegistering(nowMs: Long) {
        lastMs = nowMs
    }

    /** 제스처를 알아들었다 */
    fun onGesture(nowMs: Long) {
        lastMs = nowMs
    }

    /** 지금 보러 오기를 불러도 되나 */
    fun allowsCheckIn(nowMs: Long): Boolean = nowMs - lastMs > quietMs

    companion object {
        /** 보러 오기가 충격 뒤 약 17초에 나오므로 그보다 넉넉히 */
        const val QUIET_MS = 25_000L
    }
}
