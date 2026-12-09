// 세션이 켜고 끄는 실제 부품 (#216): 펫 채팅(ChatHub), 보호자 질문 받기(GuardianRelay), 로봇카 이름·사진(PetProfile).
package com.watchout.mobile.session

import android.content.Context
import com.watchout.mobile.AppContainer
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.chat.RemoteTarget

/**
 * [AccountSession]이 부르는 실제 일. 메인 스레드에서 불린다.
 * 내 이름은 앱에서 정한 이름([com.watchout.mobile.profile.NameStore]), 없으면 계정 이름.
 */
class AppSessionTargets(context: Context, private val container: AppContainer) : SessionTargets {
    private val app = context.applicationContext

    /** 앱에서 쓰는 내 이름 (보호자 질문 답장·보호자 모드 묻는 사람 이름) */
    private fun nameOf(uid: String): String =
        container.nameStore.get(uid)
            ?: container.authRepository.currentUser.value?.takeIf { it.uid == uid }?.shownName
            ?: ""

    override fun openAccount(uid: String) {
        ChatHub.useAccount(uid)
        PetProfile.useAccount(app, uid)
    }

    override fun startPatient(uid: String) {
        ChatHub.remote = null
        PetProfile.syncUp(app, uid, container.profileRepository)
        container.guardianRelay.startInbox(uid, patientName = { nameOf(uid) }, petName = { PetProfile.name.value })
    }

    override fun startGuardian(uid: String, patientUid: String?) {
        container.guardianRelay.stopInbox() // 보호자 폰은 질문에 답하지 않는다 (환자 모드에서 바꿔 왔을 때)
        ChatHub.remote = patientUid?.let { RemoteTarget(it, uid, nameOf(uid)) }
        PetProfile.follow(patientUid, container.profileRepository)
    }

    override fun pause() {
        container.guardianRelay.stopInbox()
        ChatHub.remote = null
    }

    override fun signedOut() {
        pause()
        PetProfile.reset()
    }
}
