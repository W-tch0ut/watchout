package com.watchout.mobile.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.watchout.mobile.WatchOutApp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * FCM 푸시를 받는 곳 (#77). 앱이 꺼져 있어도 안드로이드가 이 서비스를 깨워서 부른다.
 *
 * - [onMessageReceived]: 낙상 푸시(data 메시지)면 [AlertNotifier]로 알림창에 띄운다.
 * - [onNewToken]: 푸시 주소가 바뀌면 로그인한 계정 아래에 다시 저장한다.
 */
class WatchOutMessagingService : FirebaseMessagingService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onMessageReceived(message: RemoteMessage) {
        val push = FallPush.parse(message.data) ?: return
        AlertNotifier(this).show(push)
    }

    override fun onNewToken(token: String) {
        val container = (application as WatchOutApp).container
        val uid = container.authRepository.currentUser.value?.uid
        scope.launch { container.pushRegistrar.onNewToken(uid, token) }
    }
}
