package com.watchout.wear.demo

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.FallAlertTimer
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.gesture.WatchLink

/**
 * 감지 서비스의 낙상 쪽 ([WatchOutService]). 모두 메인 스레드에서 부른다.
 *
 * - 낙상 의심 → "괜찮으세요?" 10초 카운트다운([FallAlertTimer]). 취소가 없으면 폰에 낙상 의심을 보낸다
 *   (→ 로봇카가 카메라로 확인)
 * - "쿵!"·갤럭시 낙상 감지 → 로봇카가 바로 보러 온다 (source "check", 같은 넘어짐은 한 번만)
 * - 로봇카의 확인 결과(폰이 전달)를 화면·알림으로 보여준다
 */
class FallFlow(private val context: Context, private val notifications: ServiceNotifications) {

    private val main = Handler(Looper.getMainLooper())

    /** "쿵!" 보러 오기를 보낸 시각 (결과를 기다리는 중). 없으면 null */
    private var checkInAt: Long? = null
    private val fallTimer = FallAlertTimer()
    private var fallImpactG = 0f
    private var fallSource = ""

    /**
     * "쿵!" 감지 → 로봇카가 강아지처럼 무슨 일 있나 보러 와서 **카메라로 확인**한다 (#45).
     * 낙상 확인과 같은 길(source "check")로 보낸다. 로봇카가 다른 일을 하고 있으면 폰이 보내지 않는다.
     * - 쓰러져 있으면: 낙상과 똑같이 보호자 앱 알림(사진)·문자
     * - 괜찮으면: 알림 없이 "무슨 소리가 들려서 와봤는데, 괜찮았어요" 기록만
     */
    fun checkIn(impactG: Float) {
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(
            context,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(now, impactG, CarProtocol.SOURCE_CHECK),
        )
        DemoState.log("🐶 쿵! (${"%.1f".format(impactG)}g) 로봇카가 보러 와요")
    }

    /** 낙상 의심 → "괜찮으세요?" 10초 카운트다운 */
    fun trigger(impactG: Float, source: String) {
        if (DemoState.fall?.phase == FallUi.Phase.ASKING) return
        fallImpactG = impactG
        fallSource = source
        fallTimer.reset()
        fallTimer.start(System.currentTimeMillis())
        DemoState.fall = FallUi(FallUi.Phase.ASKING, 10, "괜찮으세요?")
        DemoState.log("⚠ 낙상 의심 (${"%.1f".format(impactG)}g)")
        Haptics.pulse(context, longArrayOf(0, 500, 300, 500, 300, 500))
        notifications.notifyFall("괜찮으세요?", "10초 안에 '괜찮아요'를 누르지 않으면 로봇카가 확인하러 갑니다", withCancel = true)
        main.post(fallTick)
    }

    private val fallTick = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            when (fallTimer.tick(now)) {
                FallAlertTimer.Phase.COUNTDOWN -> {
                    DemoState.fall = FallUi(FallUi.Phase.ASKING, fallTimer.secondsLeft(now), "괜찮으세요?")
                    if (fallTimer.secondsLeft(now) % 3 == 0) Haptics.pulse(context, longArrayOf(0, 200))
                    main.postDelayed(this, 250)
                }
                FallAlertTimer.Phase.SEND -> {
                    PhoneLink.sendToPhone(
                        context,
                        WatchLink.MSG_FALL,
                        CarProtocol.fallSuspected(now, fallImpactG, fallSource),
                    )
                    DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "로봇카가 확인하러 가는 중…")
                    DemoState.log("🚗 폰 → 로봇카에 낙상 확인 요청")
                    notifications.notifyFall("로봇카가 확인하러 가는 중", "카메라로 상태를 확인합니다", withCancel = false)
                }
                else -> Unit
            }
        }
    }

    /**
     * 갤럭시 워치가 넘어짐을 감지했다 → 사용자가 답하기 전에 로봇카가 **바로 보러 온다** ("쿵!"과 같은 길).
     * 방금 "쿵!"으로 이미 부른 경우(같은 넘어짐)나 낙상 처리 중이면 다시 부르지 않는다.
     * 30초 동안 삼성 화면에 답이 없으면 [sendSamsungFall]이 따로 진짜 낙상 의심을 보낸다.
     */
    fun samsungCheckIn() {
        if (DemoState.fall != null) return
        if (checkInAt?.let { System.currentTimeMillis() - it < SAMSUNG_SAME_FALL_MS } == true) {
            DemoState.log("· 갤럭시 낙상 감지: 로봇카가 이미 보러 오는 중")
            return
        }
        val now = System.currentTimeMillis()
        checkInAt = now
        PhoneLink.sendToPhone(context, WatchLink.MSG_FALL, CarProtocol.fallSuspected(now, 0f, CarProtocol.SOURCE_CHECK))
        DemoState.log("🐶 갤럭시가 넘어짐을 감지했어요 → 로봇카가 보러 와요")
    }

    /**
     * 갤럭시 워치 기본 낙상 감지가 넘어짐을 알렸고, 삼성 화면에서 30초간 응답이 없었다 (#45, [SamsungFallListener]).
     * "괜찮아요"는 삼성 화면이 이미 물었으므로 우리 10초 카운트다운 없이 바로 로봇카 확인을 요청한다.
     * 우리 감지가 이미 같은 넘어짐을 처리 중이면 겹치지 않게 무시한다.
     */
    fun sendSamsungFall() {
        val phase = DemoState.fall?.phase
        // CONFIRMED: 바로 보러 온 로봇카가 이미 쓰러짐을 확인해 보호자에게 알렸다 → 또 보내지 않는다
        if (phase == FallUi.Phase.ASKING || phase == FallUi.Phase.SENT || phase == FallUi.Phase.CONFIRMED) {
            DemoState.log("· 삼성 낙상 감지: 이미 처리 중이라 건너뜀")
            return
        }
        PhoneLink.sendToPhone(
            context,
            WatchLink.MSG_FALL,
            CarProtocol.fallSuspected(System.currentTimeMillis(), 0f, SamsungFallWatcher.SOURCE),
        )
        DemoState.fall = FallUi(FallUi.Phase.SENT, 0, "갤럭시 낙상 감지 → 로봇카가 확인하러 가는 중…")
        DemoState.log("🆘 갤럭시 워치 낙상 감지 → 폰 → 로봇카에 확인 요청")
        notifications.notifyFall("로봇카가 확인하러 가는 중", "갤럭시 워치 낙상 감지에 응답이 없어 카메라로 확인합니다", withCancel = false)
    }

    /** "괜찮아요": 카운트다운 중이면 취소, 결과 화면이면 닫기 */
    fun cancel() {
        if (fallTimer.cancel()) {
            main.removeCallbacks(fallTick)
            DemoState.fall = FallUi(FallUi.Phase.CANCELLED, 0, "괜찮다고 하셔서 알리지 않았어요")
            DemoState.log("🙆 괜찮아요 (취소)")
            Haptics.stop(context)
        } else {
            DemoState.fall = null // 결과 화면 닫기
        }
        notifications.cancelFall()
        main.postDelayed({ if (DemoState.fall?.phase == FallUi.Phase.CANCELLED) DemoState.fall = null }, 3000)
    }

    /** 로봇카의 낙상 확인 결과 (폰이 전달) */
    fun showResult(json: String) {
        val r = CarProtocol.parseFallResult(json) ?: return
        // "쿵!" 보러 온 결과가 괜찮음이면 팝업 없이 기록만 (#45)
        val wasCheckIn = checkInAt?.let { System.currentTimeMillis() - it < CHECK_IN_WAIT_MS } == true
        checkInAt = null
        if (wasCheckIn && !r.confirmed && DemoState.fall == null) {
            DemoState.log(r.message.ifEmpty { "🐶 무슨 소리가 들려서 와봤는데, 괜찮았어요" })
            return
        }
        DemoState.fall = FallUi(
            if (r.confirmed) FallUi.Phase.CONFIRMED else FallUi.Phase.NOT_CONFIRMED,
            0,
            r.message.ifEmpty { if (r.confirmed) "보호자에게 알렸어요" else "쓰러진 모습이 보이지 않았어요" },
        )
        DemoState.log(if (r.confirmed) "📨 낙상 확인 → 보호자 알림" else "👀 낙상 아님")
        notifications.notifyFall(if (r.confirmed) "보호자에게 알렸어요" else "낙상이 아니었어요", r.message, withCancel = false)
    }

    /**
     * 서비스가 끝날 때. 예약한 일(카운트다운 틱, 취소 화면 닫기)을 지운다.
     * TODO: 카운트다운 중에 서비스가 끝나면 낙상 의심을 보내지 않고 화면도 "괜찮으세요?"에 남는다.
     *  그때 바로 보낼지·취소할지는 팀에서 정한다 (지금은 예전 동작 그대로).
     */
    fun release() {
        main.removeCallbacksAndMessages(null)
    }

    companion object {
        private const val CHECK_IN_WAIT_MS = 5 * 60 * 1000L

        /** "쿵!" 보러 오기 뒤 이 시간 안에 갤럭시 낙상 감지가 오면 같은 넘어짐으로 본다 */
        private const val SAMSUNG_SAME_FALL_MS = 60_000L
    }
}
