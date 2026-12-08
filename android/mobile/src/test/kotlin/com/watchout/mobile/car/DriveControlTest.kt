// DriveControl 시험 (#205): 잠금·저절로 잠김, 손가락 위치 → 속도, 장애물에 막혔을 때 앞으로 못 감.
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class DriveControlTest {
    private var clock = 1_000_000L
    private val drive = DriveControl { clock }

    @Test
    fun `처음에는 잠겨 있어서 밀어도 속도가 없다`() {
        assertFalse(drive.isUnlocked())
        assertNull(drive.speedFor(DriveInput(y = 1f)))
    }

    @Test
    fun `조종 시작하면 열리고 1분 동안 안 만지면 다시 잠긴다`() {
        drive.startManual()
        assertTrue(drive.isUnlocked())
        clock += DriveControl.MANUAL_IDLE_MS - 1
        assertTrue(drive.isUnlocked())
        clock += 1
        assertFalse(drive.isUnlocked())
        assertEquals(DriveUnlock.LOCKED, drive.unlock)
    }

    @Test
    fun `만지고 있으면 잠기는 시간이 미뤄진다`() {
        drive.startManual()
        clock += 50_000
        drive.touched()
        clock += 50_000
        assertTrue(drive.isUnlocked())
    }

    @Test
    fun `낙상 확인 뒤에는 5분 동안 열린다`() {
        drive.unlockAfterFall()
        assertEquals(DriveUnlock.AFTER_FALL, drive.unlock)
        clock += DriveControl.FALL_IDLE_MS - 1
        assertTrue(drive.isUnlocked())
        clock += 1
        assertFalse(drive.isUnlocked())
    }

    @Test
    fun `조종 중에 낙상 확인이 와도 조종 모드는 그대로`() {
        drive.startManual()
        drive.unlockAfterFall()
        assertEquals(DriveUnlock.MANUAL, drive.unlock)
    }

    @Test
    fun `조종 끝을 누르면 잠긴다`() {
        drive.startManual()
        drive.lock()
        assertNull(drive.speedFor(DriveInput(y = 1f)))
    }

    @Test
    fun `위는 앞, 아래는 뒤(느리게), 오른쪽은 오른쪽 옆걸음, 회전 버튼은 돌기`() {
        drive.startManual()
        assertEquals(DriveSpeed(DriveControl.MAX_FORWARD_MPS, 0.0, 0.0), drive.speedFor(DriveInput(y = 1f)))
        assertEquals(DriveSpeed(-DriveControl.MAX_BACK_SIDE_MPS, 0.0, 0.0), drive.speedFor(DriveInput(y = -1f)))
        // 화면 오른쪽 = 로봇카 오른쪽 = ROS 왼쪽 +의 반대
        assertEquals(DriveSpeed(0.0, -DriveControl.MAX_BACK_SIDE_MPS, 0.0), drive.speedFor(DriveInput(x = 1f)))
        assertEquals(DriveSpeed(0.0, 0.0, DriveControl.TURN_RAD_S), drive.speedFor(DriveInput(rotate = 1)))
        assertEquals(DriveSpeed(0.0, 0.0, -DriveControl.TURN_RAD_S), drive.speedFor(DriveInput(rotate = -1)))
    }

    @Test
    fun `가운데 둘레는 0이고 바깥은 부드럽게 커진다`() {
        drive.startManual()
        assertEquals(DriveSpeed(0.0, 0.0, 0.0), drive.speedFor(DriveInput(x = 0.1f, y = -0.1f)))
        assertTrue(DriveInput(x = 0.1f, y = 0.1f).idle)
        val half = drive.speedFor(DriveInput(y = 0.575f))!!.vx // 0.15~1 사이 가운데
        assertEquals(DriveControl.MAX_FORWARD_MPS / 2, half, 1e-6)
    }

    @Test
    fun `손가락을 바깥으로 끌어도 최대 속도를 넘지 않는다`() {
        drive.startManual()
        assertEquals(DriveControl.MAX_FORWARD_MPS, drive.speedFor(DriveInput(y = 3f))!!.vx, 1e-9)
    }

    @Test
    fun `조종 중 로봇카가 막혀 섰다고 하면 잠시 앞으로 못 가고 뒤·옆·돌기는 된다`() {
        drive.startManual()
        assertTrue(drive.onCarState("stopped", driving = true))
        assertTrue(drive.forwardBlocked())
        val s = drive.speedFor(DriveInput(x = 1f, y = 1f, rotate = 1))!!
        assertEquals(0.0, s.vx) // 앞은 막힘
        assertEquals(-DriveControl.MAX_BACK_SIDE_MPS, s.vy) // 옆은 됨
        assertEquals(DriveControl.TURN_RAD_S, s.wz)
        assertEquals(-DriveControl.MAX_BACK_SIDE_MPS, drive.speedFor(DriveInput(y = -1f))!!.vx) // 뒤는 됨
        clock += DriveControl.BLOCK_HOLD_MS
        assertFalse(drive.forwardBlocked()) // 시간이 지나면 다시 앞으로 해 본다
        assertEquals(DriveControl.MAX_FORWARD_MPS, drive.speedFor(DriveInput(y = 1f))!!.vx)
    }

    @Test
    fun `조종하지 않을 때 온 stopped나 다른 상태는 막힘이 아니다`() {
        drive.startManual()
        assertFalse(drive.onCarState("stopped", driving = false)) // 이리 와 중 장애물 등
        assertFalse(drive.onCarState("moving", driving = true))
        assertFalse(drive.forwardBlocked())
    }

    @Test
    fun `잠그면 막힘도 풀린다`() {
        drive.startManual()
        drive.onCarState("stopped", driving = true)
        drive.lock()
        drive.startManual()
        assertFalse(drive.forwardBlocked())
        assertNotNull(drive.speedFor(DriveInput(y = 1f)))
    }
}
