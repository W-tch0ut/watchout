// 워치가 켜졌을 때·앱이 업데이트됐을 때 감지 서비스를 다시 켠다.
// 전에는 워치를 껐다 켜면 앱을 열 때까지 낙상·제스처 감지가 꺼져 있었다 (2026-12-15 R935N 재부팅 뒤 실물).
package com.watchout.wear.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * `BOOT_COMPLETED`(워치 켜짐)·`MY_PACKAGE_REPLACED`(앱 업데이트로 서비스가 죽음)에 [WatchOutService.sync]를 부른다.
 * 켜 둘 때인지([WatchOutService.shouldRun]: 보호자 워치가 아니고 낙상 감지가 켜져 있음)는 sync가 정한다.
 * 이 두 방송을 받는 동안은 백그라운드에서도 포그라운드 서비스를 시작할 수 있다(health 종류는 부팅 시작 제한 목록에 없음).
 * 그래도 막히면 sync가 "눌러서 켜기" 알림을 띄운다.
 *
 * 실제 앱 매니페스트(src/app)에만 등록한다(도구 앱은 감지 서비스를 쓰지 않음).
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        Log.i(TAG, "${intent.action} → 감지 서비스 맞추기")
        WatchOutService.sync(context.applicationContext)
    }

    private companion object {
        const val TAG = "WatchOutBoot"
    }
}
