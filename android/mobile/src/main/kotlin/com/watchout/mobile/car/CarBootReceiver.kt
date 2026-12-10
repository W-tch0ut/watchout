// 폰을 다시 켜거나 앱을 업데이트한 뒤 마지막 로봇카에 다시 붙는다 (#216).
package com.watchout.mobile.car

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * 폰이 켜졌을 때(`BOOT_COMPLETED`)와 앱이 업데이트됐을 때(`MY_PACKAGE_REPLACED`) 부른다 (#216).
 * 사용자가 연결해 둔 로봇카가 있으면([LastCarStore]) 연결 서비스를 다시 켠다. 없으면 아무것도 하지 않는다.
 *
 * 안드로이드 12+는 앱이 뒤에 있을 때 포그라운드 서비스를 못 켜게 막지만, 이 두 방송을 받은 때는 예외다.
 * 안드로이드 15+는 부팅 방송에서 켤 수 없는 서비스 종류가 있는데(dataSync·camera 등) 우리 종류(connectedDevice)는 아니다.
 * 그래도 막히면 [CarConnectionService.resume]이 조용히 넘어가고, 다음에 앱을 열거나 연결하면 붙는다.
 */
class CarBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        CarConnectionService.resume(context)
    }
}
