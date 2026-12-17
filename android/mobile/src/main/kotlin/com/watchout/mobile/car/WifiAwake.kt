// 로봇카가 일하는 동안 폰 와이파이 절전을 끄는 잠금 (#298). BusyWakeHold가 CPU 잠금과 함께 쥐고 놓는다.
package com.watchout.mobile.car

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper

/**
 * 로봇카가 일하는 동안만 폰 와이파이 절전을 끈다 (#298).
 *
 * 화면이 꺼지면 폰은 CPU를 깨워 두어도(부분 wakelock) **와이파이 절전**에 들어가, 보낼 패킷을 모았다가
 * 공유기 신호(DTIM) 때 한꺼번에 보낸다. 그래서 1초 확인 편지가 1~5초씩 늦게 닿아(2026-12-16 실물)
 * 차가 "폰과 끊김"으로 멈췄다. 앱은 와이파이 잠금을 한 번도 쓰지 않았다(`dumpsys wifi`의 WifiLock 기록이 빔).
 *
 * - 두 가지 잠금을 같이 쥔다.
 *   - `WIFI_MODE_FULL_HIGH_PERF`: 화면이 꺼져 있어도 절전을 끈다 (Android 14부터 "권장 안 함"이지만 아직 동작한다).
 *   - `WIFI_MODE_FULL_LOW_LATENCY` (Android 10+): 앱이 앞에 보이고 화면이 켜져 있을 때 지연을 더 줄인다.
 * - [hold]는 [ms] 뒤 저절로 놓는다 (와이파이 잠금은 wakelock과 달리 시간 제한이 없어서 직접 센다).
 *   같은 시간 동안 CPU wakelock도 쥐고 있어 그사이 폰이 잠들어 타이머가 멈추지 않는다.
 * - 쥔 횟수를 세지 않는다: 여러 번 쥐어도 [release] 한 번에 풀린다.
 *
 * 쥘지 말지(일하는 동안·명령 직후)는 [BusyWakeHold]가 정한다. 이 클래스는 쥐고 놓기만 한다.
 */
class WifiAwake(context: Context) {
    private val wifi = context.applicationContext.getSystemService(WifiManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private val releaseLater = Runnable { release() }

    @Suppress("DEPRECATION") // HIGH_PERF: 화면이 꺼졌을 때 절전을 끄는 것은 이것뿐이다
    private val highPerf: WifiManager.WifiLock? =
        wifi?.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "WatchOut:carBusyWifi")
            ?.apply { setReferenceCounted(false) }

    private val lowLatency: WifiManager.WifiLock? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            wifi?.createWifiLock(WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "WatchOut:carBusyWifiLow")
                ?.apply { setReferenceCounted(false) }
        } else {
            null
        }

    /** [ms] 동안 와이파이 절전을 끈다. 이미 쥐고 있으면 그 시간부터 다시 센다 */
    @Synchronized
    fun hold(ms: Long) {
        runCatching { highPerf?.acquire() }
        runCatching { lowLatency?.acquire() }
        main.removeCallbacks(releaseLater)
        main.postDelayed(releaseLater, ms)
    }

    /** 놓는다 (쥐지 않았으면 아무것도 안 함) */
    @Synchronized
    fun release() {
        main.removeCallbacks(releaseLater)
        highPerf?.takeIf { it.isHeld }?.let { runCatching { it.release() } }
        lowLatency?.takeIf { it.isHeld }?.let { runCatching { it.release() } }
    }
}
