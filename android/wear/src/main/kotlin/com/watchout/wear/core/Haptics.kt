// 워치 진동 한곳 모음: 패턴 진동(pulse), 한 번 진동(oneShot), 멈춤(stop).
// 감지 서비스·낙상 묻기·제스처 등록·빛 신호·개발 도구·음성 화면이 함께 쓴다.
package com.watchout.wear.core

import android.content.Context
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager

/** 진동 (서비스·등록·개발 도구·음성 화면에서 함께 쓴다) */
object Haptics {
    private fun vibrator(context: Context): Vibrator =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            context.getSystemService(VibratorManager::class.java).defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            context.getSystemService(Vibrator::class.java)
        }

    /** [pattern]: 쉬기, 떨림, 쉬기, 떨림 … (ms) */
    fun pulse(context: Context, pattern: LongArray) =
        vibrator(context).vibrate(VibrationEffect.createWaveform(pattern, -1))

    /** [ms] 동안 한 번 (기본 세기) */
    fun oneShot(context: Context, ms: Long) =
        vibrator(context).vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE))

    fun stop(context: Context) = vibrator(context).cancel()
}
