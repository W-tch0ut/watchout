// FCM 푸시를 받는 서비스 (#77·#113). 앱이 꺼져 있어도 안드로이드가 깨운다.
// 낙상 푸시 → 알림창(AlertNotifier), 보호자 채팅 질문 → 펫이 답 쓰기(GuardianRelay), 새 토큰 → 다시 저장.
package com.watchout.mobile.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.watchout.mobile.WatchOutApp
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull

/**
 * FCM 푸시를 받는 곳 (#77). 앱이 꺼져 있어도 안드로이드가 이 서비스를 깨워서 부른다.
 *
 * - [onMessageReceived]: 낙상 푸시(data 메시지)면 [AlertNotifier]로 알림창에 띄운다.
 *   보호자 채팅 질문(`guardian_chat`, #113)이면 화면 없이 펫이 답을 쓴다.
 * - [onNewToken]: 푸시 주소가 바뀌면 로그인한 계정 아래에 다시 저장한다.
 */
class WatchOutMessagingService : FirebaseMessagingService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onMessageReceived(message: RemoteMessage) {
        // 보호자가 채팅으로 가족 상태를 물었다 → 앱이 꺼져 있어도 답을 쓴다 (#113, 화면에 띄우지 않는다)
        if (message.data["type"] == TYPE_GUARDIAN_CHAT) {
            answerGuardian(message.data["patientUid"])
            return
        }
        val push = FallPush.parse(message.data) ?: return
        AlertNotifier(this).show(push)
    }

    private fun answerGuardian(patientUid: String?) {
        val container = (application as WatchOutApp).container
        val user = container.authRepository.currentUser.value ?: return
        if (patientUid != user.uid) return // 이 폰에 로그인한 환자 앞으로 온 것만
        val name = container.nameStore.get(user.uid) ?: user.shownName
        // 계정의 채팅·로봇카 이름은 앱이 켜질 때 세션(AccountSession)이 이미 열었다. 같은 계정이면 다시 열지 않는다
        PetProfile.useAccount(this, user.uid)
        ChatHub.useAccount(user.uid)
        // onMessageReceived가 끝나기 전에 답을 다 쓰도록 기다린다 (짧게)
        runBlocking {
            withTimeoutOrNull(ANSWER_TIMEOUT_MS) { container.guardianRelay.answerPending(user.uid, name, PetProfile.name.value) }
        }
    }

    override fun onNewToken(token: String) {
        val container = (application as WatchOutApp).container
        val uid = container.authRepository.currentUser.value?.uid
        scope.launch { container.pushRegistrar.onNewToken(uid, token) }
    }

    private companion object {
        /** 보호자가 채팅으로 가족 상태를 물었다는 푸시 (서버 함수가 보낸다, #113) */
        const val TYPE_GUARDIAN_CHAT = "guardian_chat"

        /** 보호자 질문에 답을 쓰며 기다리는 최대 시간 */
        const val ANSWER_TIMEOUT_MS = 8_000L
    }
}
