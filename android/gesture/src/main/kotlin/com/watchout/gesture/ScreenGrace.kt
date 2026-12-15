package com.watchout.gesture

/**
 * "화면 볼 때만" 제스처를 받을 때, 화면이 방금 꺼진 것도 본 것으로 쳐 주는 판단.
 *
 * Wear OS의 "손목 내리면 화면 끄기"(ungaze)는 손목을 아래로 까딱하는 손짓에도 걸려서, 손목을 들어 화면을 켠 뒤
 * 제스처를 하는 **도중에** 화면이 꺼진다(2026-12-15 실물: SM-R935N·SM-L335N 둘 다, 켜고 약 1.7초 뒤 꺼짐).
 * 그래서 동작이 끝난 때 화면이 꺼져 있어도, 꺼진 지 [graceMs] 안이면 화면을 보던 중으로 본다.
 *
 * 시간은 센서 샘플과 같은 기기 시간(부팅 뒤 ms, `elapsedRealtime`)으로 준다. 처음 알린 상태가 꺼짐이면
 * 봐 주는 시간 없이 바로 꺼진 것으로 본다(감지를 켤 때 이미 꺼져 있던 화면). 아무것도 알리기 전에는 켜진 것으로 본다.
 */
class ScreenGrace(private val graceMs: Long = GRACE_MS) {
    init {
        require(graceMs >= 0) { "graceMs는 0 이상" }
    }

    /** 아직 아무것도 안 알렸으면 null */
    private var on: Boolean? = null
    private var offAtMs = Long.MIN_VALUE / 2

    /** 화면이 켜졌거나(true) 꺼졌을 때(false). 꺼짐은 처음 꺼진 때만 기억한다 (꺼짐 소식이 두 번 와도 늘어나지 않게) */
    fun onScreen(screenOn: Boolean, nowMs: Long) {
        if (!screenOn && on == true) offAtMs = nowMs
        on = screenOn
    }

    /** 지금 켜져 있거나, 꺼진 지 [graceMs] 안인가 */
    fun seen(nowMs: Long): Boolean = on != false || nowMs - offAtMs <= graceMs

    companion object {
        /** 손목을 내리며 화면이 꺼진 뒤에도 제스처를 받는 시간. 부르기 손짓 하나가 끝나기까지 넉넉히 */
        const val GRACE_MS = 3000L
    }
}
