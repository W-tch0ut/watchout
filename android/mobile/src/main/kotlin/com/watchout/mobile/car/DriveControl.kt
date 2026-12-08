// 폰 조이스틱 조종의 규칙 (#205): 언제 움직일 수 있나(잠금), 손가락 위치 → 속도, 장애물에 막혔을 때.
// 화면·통신을 모르는 순수한 계산이라 JVM 테스트(DriveControlTest)로 확인한다.
package com.watchout.mobile.car

import com.watchout.gesture.CarProtocol
import kotlin.math.abs

/** 조이스틱이 왜 열려 있나 */
enum class DriveUnlock {
    /** 잠김: 조이스틱을 그리지만 움직이지 않는다 */
    LOCKED,

    /** 사용자가 🎮 조종 시작을 눌렀다 */
    MANUAL,

    /** 낙상 때 로봇카가 사람을 찾아가 확인을 마쳤다 (#205) */
    AFTER_FALL,
}

/**
 * 손가락 입력 한 장.
 * @property x 조이스틱 좌우 (-1 왼쪽 ~ +1 오른쪽)
 * @property y 조이스틱 위아래 (-1 아래 ~ +1 위). 위가 앞
 * @property rotate 회전 버튼: +1 왼쪽으로 돌기(시계 반대), -1 오른쪽으로 돌기, 0 안 누름
 */
data class DriveInput(val x: Float = 0f, val y: Float = 0f, val rotate: Int = 0) {
    /** 손가락이 아무것도 누르고 있지 않은가 (가운데 둘레 [DriveControl.DEAD_ZONE] 안이면 안 누른 것) */
    val idle: Boolean get() = abs(x) < DriveControl.DEAD_ZONE && abs(y) < DriveControl.DEAD_ZONE && rotate == 0
}

/** 로봇카로 보낼 속도. ROS와 같은 뜻: [vx] 앞 +, [vy] 왼쪽 +, [wz] 왼쪽(시계 반대) + */
data class DriveSpeed(val vx: Double, val vy: Double, val wz: Double)

/**
 * 폰 조이스틱 조종의 규칙 (#205).
 *
 * **언제 움직일 수 있나** — 아무 때나 움직이면 위험해서 평소에는 잠가 둔다.
 * - 🎮 조종 시작([startManual])을 누르면 열린다. [MANUAL_IDLE_MS] 동안 만지지 않으면 저절로 다시 잠긴다.
 * - 낙상 때 로봇카가 사람을 찾아가 확인을 마치면([unlockAfterFall]) 열린다. 사람 상태를 둘러보는 용도라
 *   [FALL_IDLE_MS] 동안 만지지 않으면 잠긴다.
 * - 조종 끝([lock]), 로봇카 연결이 끊기면 잠긴다.
 *
 * **속도** — 위아래는 앞뒤, 좌우는 옆걸음(메카넘 바퀴), 회전 버튼은 제자리 돌기.
 * 가운데 둘레([DEAD_ZONE])는 0으로 본다. 앞은 [MAX_FORWARD_MPS], 뒤·옆은 [MAX_BACK_SIDE_MPS](카메라가 못 봐서 느리게).
 * 로봇카도 같은 상한으로 한 번 더 자른다 (car/motion.py `plan_drive`).
 *
 * **장애물** — 조종 중 로봇카가 "막혀 섰다"(state `stopped`)고 알리면 [BLOCK_HOLD_MS] 동안 앞으로 가는 값을 0으로 만든다.
 * 로봇카도 장애물 앞에서 서지만(#80), 폰에서도 앞으로 보내지 않아 차가 장애물 쪽으로 다시 밀지 않게 한다.
 * 뒤로·옆으로·돌기는 그대로 된다 (비켜 나갈 수 있게). 시간이 지나면 다시 앞으로 해 보고, 아직 막혀 있으면 로봇카가 또 알린다.
 *
 * @param now 지금 시각(ms). 테스트에서는 가짜 시계를 넣는다
 */
class DriveControl(private val now: () -> Long = System::currentTimeMillis) {
    var unlock: DriveUnlock = DriveUnlock.LOCKED
        private set
    private var lastTouchAt = 0L
    private var blockedUntil = 0L

    /** 🎮 조종 시작 */
    fun startManual() = open(DriveUnlock.MANUAL)

    /** 낙상 확인을 마친 로봇카를 살펴보러 움직일 수 있게 연다. 사용자가 이미 조종 중이면 그대로 둔다 */
    fun unlockAfterFall() {
        if (unlock == DriveUnlock.MANUAL) touched() else open(DriveUnlock.AFTER_FALL)
    }

    /** 조종 끝 (버튼, 연결 끊김) */
    fun lock() {
        unlock = DriveUnlock.LOCKED
        blockedUntil = 0L
    }

    private fun open(why: DriveUnlock) {
        unlock = why
        blockedUntil = 0L
        touched()
    }

    /** 손가락이 조이스틱·회전 버튼을 만지고 있다 (잠기는 시간을 미룬다) */
    fun touched() {
        lastTouchAt = now()
    }

    /** 지금 움직일 수 있나. 오래 안 만졌으면 여기서 잠근다 */
    fun isUnlocked(): Boolean {
        val limit = when (unlock) {
            DriveUnlock.LOCKED -> return false
            DriveUnlock.MANUAL -> MANUAL_IDLE_MS
            DriveUnlock.AFTER_FALL -> FALL_IDLE_MS
        }
        if (now() - lastTouchAt >= limit) lock()
        return unlock != DriveUnlock.LOCKED
    }

    /**
     * 로봇카 상태를 받았다. 조종 중([driving])에 막혀 섰다고 하면 잠시 앞으로 못 가게 한다.
     * @return 이번에 "막힘"이 됐으면 true (화면이 알림을 띄운다)
     */
    fun onCarState(state: String?, driving: Boolean): Boolean {
        if (!driving || state != CarProtocol.STATE_STOPPED) return false
        blockedUntil = now() + BLOCK_HOLD_MS
        return true
    }

    /** 지금 앞으로 못 가는 중인가 (장애물 알림을 보여 준다) */
    fun forwardBlocked(): Boolean = now() < blockedUntil

    /** 손가락 입력 → 보낼 속도. 잠겨 있으면 null. 아무것도 안 누르면 0 속도 */
    fun speedFor(input: DriveInput): DriveSpeed? {
        if (!isUnlocked()) return null
        val x = deadZone(input.x)
        val y = deadZone(input.y)
        var vx = if (y > 0) y * MAX_FORWARD_MPS else y * MAX_BACK_SIDE_MPS
        if (vx > 0 && forwardBlocked()) vx = 0.0
        // 화면 오른쪽 = 로봇카 오른쪽 = ROS에서는 왼쪽 +라서 부호를 뒤집는다
        // (0일 때 -0.0이 되어 메시지에 "-0.0"이 찍히지 않게 따로)
        val vy = if (x == 0.0) 0.0 else -x * MAX_BACK_SIDE_MPS
        val wz = input.rotate.coerceIn(-1, 1) * TURN_RAD_S
        return DriveSpeed(vx, vy, wz)
    }

    /** 가운데 둘레는 0, 그 바깥은 0~1로 다시 늘린다 (가장자리에서 최대 속도) */
    private fun deadZone(v: Float): Double {
        val a = abs(v).coerceAtMost(1f)
        if (a < DEAD_ZONE) return 0.0
        val scaled = (a - DEAD_ZONE) / (1f - DEAD_ZONE)
        return (if (v > 0) scaled else -scaled).toDouble()
    }

    companion object {
        /** 조이스틱 가운데 이만큼(반지름 비율)은 0으로 본다 (손가락 떨림) */
        const val DEAD_ZONE = 0.15f

        /** 앞으로 가장 빠르게 (m/s). 로봇카 상한은 0.3, 실내라 조금 낮게 */
        const val MAX_FORWARD_MPS = 0.25

        /** 뒤로·옆으로 가장 빠르게 (m/s). 카메라가 못 보는 쪽이라 로봇카 상한(0.15)과 같다 */
        const val MAX_BACK_SIDE_MPS = 0.15

        /** 회전 버튼을 누르고 있을 때 도는 빠르기 (rad/s, 약 46°/초) */
        const val TURN_RAD_S = 0.8

        /** 손가락이 닿아 있는 동안 이만큼마다 다시 보낸다. 로봇카는 0.5초 안에 다음이 없으면 선다 */
        const val SEND_EVERY_MS = 150L

        /** 🎮 조종 시작 뒤 이만큼 안 만지면 다시 잠근다 */
        const val MANUAL_IDLE_MS = 60_000L

        /** 낙상 확인 뒤 열린 조이스틱은 이만큼 안 만지면 잠근다 */
        const val FALL_IDLE_MS = 5 * 60_000L

        /** 장애물에 막혔다는 말을 받고 이만큼 앞으로 보내지 않는다 */
        const val BLOCK_HOLD_MS = 2_500L
    }
}
