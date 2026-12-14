// 🕹 보호자 실시간 영상 화면의 조이스틱 (#205, 2026-12-09 사용자 결정).
// 낙상 확인 뒤 환자 폰 조이스틱을 저절로 여는 대신, 보호자가 📹 실시간 영상을 보는 동안 로봇카를 움직여 살펴본다.
// 보호자 폰 → Realtime Database live/{환자}/drive → 로봇카(cloud.remote_drive)가 듣고 폰 조이스틱과 같은 drive로 움직인다.
// 형식·안전은 docs/guardian-video.md "보호자 조이스틱"이 기준이다.
package com.watchout.mobile.video

import com.watchout.mobile.car.DriveControl
import com.watchout.mobile.car.DriveInput
import com.watchout.mobile.car.DriveSpeed
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

/** live/{환자}/drive에 쓰는 일. 실제는 [FirebaseGuardianDriveApi], 테스트는 가짜 */
fun interface GuardianDriveApi {
    /** 실패하면 예외 (보는 시간이 끝나 규칙이 거절 등) */
    suspend fun write(patientUid: String, value: Map<String, Any>)
}

/** Realtime Database에 덮어쓴다 */
object FirebaseGuardianDriveApi : GuardianDriveApi {
    override suspend fun write(patientUid: String, value: Map<String, Any>) {
        val db = VideoFirebase.database() ?: throw LiveViewException(null)
        db.getReference(VideoFirebase.drivePath(patientUid)).setValue(value).await()
    }
}

/**
 * 보호자 조이스틱 하나 (실시간 영상 화면 하나에 하나).
 *
 * - 손가락이 닿아 있는 동안 [SEND_EVERY_MS]마다 `{vx, vy, wz, seq, ts}`를 쓴다. seq는 쓸 때마다 하나씩 올라
 *   로봇카가 "새 값"으로 알아본다 (같은 값이 다시 와도 따르지 않는다).
 * - ts는 쓴 때(서버 시계로 맞춘 epoch ms, [stamp])다 (#258). 인터넷이 끊긴 동안 Firebase가 모아 둔 쓰기가
 *   나중에 한꺼번에 가도, 로봇카는 1.5초보다 오래된 값을 따르지 않고 규칙은 서버 시각과 10초 넘게 다른 값을 거절한다.
 *   ServerValue.TIMESTAMP는 서버에 닿은 때로 바뀌어 늦게 간 값도 새것처럼 보이므로 쓰지 않는다.
 * - 로봇카는 보호자 drive 하나에 1초만 간다(car.motion.GUARDIAN_DRIVE_HOLD_S). 인터넷이 끊기거나 이 폰이 꺼져
 *   새 값이 안 가면 로봇카는 스스로 선다.
 * - 손을 떼면 0 속도를 한 번 쓴다 (로봇카는 바로 선다). 화면을 떠날 때도 ([release]).
 * - 속도 계산(가운데 15%는 0, 앞 0.25·뒤옆 0.15m/s, 돌기 0.8rad/s)은 환자 폰과 같은 [DriveControl]을 쓴다.
 *   보호자는 이 화면을 보는 동안만 쓰므로 1분 잠금은 쓰지 않는다 (잠기면 바로 다시 연다).
 *
 * @param scope 보내기를 돌리는 범위 (화면)
 * @param background 화면을 떠난 뒤에도 마지막 0 속도를 쓰게 하는 범위
 * @param stamp 값에 넣을 지금 시각 (epoch ms). 실제는 [ServerClock.now] (폰 시계 + 서버 시계 차이)
 */
class GuardianDrive(
    private val patientUid: String,
    private val api: GuardianDriveApi,
    private val scope: CoroutineScope,
    private val background: CoroutineScope,
    now: () -> Long = System::currentTimeMillis,
    private val stamp: () -> Long = now,
) {
    private val control = DriveControl(now).also { it.startManual() }
    private var input = DriveInput()
    private var seq = 0L
    private var moving = false
    private var job: Job? = null

    private val _failed = MutableStateFlow(false)

    /** 마지막 쓰기가 실패했나 (화면에 "로봇카에 전하지 못했어요"를 띄운다) */
    val failed: StateFlow<Boolean> = _failed.asStateFlow()

    /** 손가락 입력이 바뀌었다 */
    fun setInput(next: DriveInput) {
        input = next
        if (!next.idle) control.touched()
        if (job?.isActive != true) job = scope.launch { loop() }
    }

    /** 화면을 떠난다: 보내기를 멈추고, 움직이던 중이면 0 속도를 한 번 쓴다 */
    fun release() {
        input = DriveInput()
        job?.cancel()
        job = null
        if (moving) {
            moving = false
            val stop = next(DriveSpeed(0.0, 0.0, 0.0))
            background.launch { write(stop) }
        }
    }

    private suspend fun loop() {
        while (true) {
            val i = input
            if (i.idle) {
                if (moving) {
                    moving = false
                    write(next(DriveSpeed(0.0, 0.0, 0.0)))
                }
                return
            }
            if (!control.isUnlocked()) control.startManual()
            val speed = control.speedFor(i) ?: return
            moving = true
            write(next(speed))
            delay(SEND_EVERY_MS)
        }
    }

    private fun next(s: DriveSpeed): Map<String, Any> = mapOf("vx" to s.vx, "vy" to s.vy, "wz" to s.wz, "seq" to ++seq, "ts" to stamp())

    private suspend fun write(value: Map<String, Any>) {
        _failed.value = try {
            api.write(patientUid, value)
            false
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            true // 보는 시간이 끝났거나 인터넷이 끊김. 로봇카는 새 값이 없으면 스스로 선다
        }
    }

    companion object {
        /** 손가락이 닿아 있는 동안 이만큼마다 새로 쓴다. 로봇카는 1초 안에 다음이 없으면 선다 */
        const val SEND_EVERY_MS = 200L
    }
}
