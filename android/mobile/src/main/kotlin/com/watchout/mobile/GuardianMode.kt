// 보호자 모드 화면 조립 (#50, #113): 처음이면 보호자 튜토리얼, 아니면 🔔 알림 / 💬 채팅 / ⚙️ 설정 탭.
// 연결된 가족(환자) 한 명에게 채팅을 묻고, 로봇카 이름·사진은 그 가족이 정한 것을 따른다.

package com.watchout.mobile

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.GuardianRelay
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.family.GuardianHomeViewModel
import com.watchout.mobile.ui.ChatScreen
import com.watchout.mobile.ui.FamilySection
import com.watchout.mobile.ui.GuardianHomeScreen
import com.watchout.mobile.ui.GuardianModeHome
import com.watchout.mobile.ui.GuardianOnboardingScreen
import com.watchout.mobile.ui.GuardianSettingsScreen
import com.watchout.mobile.ui.GuardianTab
import com.watchout.mobile.ui.PetEditor

/**
 * 보호자 모드 (#50, #113): 처음이면 [GuardianOnboardingScreen], 아니면 🔔 알림 / 💬 채팅 / ⚙️ 설정 탭.
 * 한 번에 한 가족만 돌본다. 채팅은 그 가족(환자) 폰에 묻고, 로봇카 이름·사진은 가족이 정한 것을 따른다.
 */
@Composable
fun GuardianMode(
    container: AppContainer,
    user: AppUser,
    sessionKey: String,
    onEditName: (String) -> Unit,
    nameOf: NameOf,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
) {
    val context = LocalContext.current

    // ── ViewModel · 돌보는 가족 ──
    val myName by rememberUpdatedState(user.shownName)
    val homeVm: GuardianHomeViewModel = viewModel(
        key = "home:$sessionKey",
        factory = GuardianHomeViewModel.factory(
            uid = user.uid,
            guardianName = { myName },
            linkRepo = container.linkRepository,
            alertRepo = container.alertRepository,
        ),
    )
    val homeState by homeVm.state.collectAsStateWithLifecycle()
    val patientUid = homeState.patients.firstOrNull()?.uid
    LaunchedEffect(patientUid, user.shownName) {
        ChatHub.remote = patientUid?.let { ChatHub.RemoteTarget(it, user.uid, user.shownName) }
        GuardianRelay.stopInbox() // 보호자 폰은 질문에 답하지 않는다 (환자 모드에서 바꿔 왔을 때)
        PetProfile.follow(patientUid, container.profileRepository)
    }
    val petName by PetProfile.name.collectAsStateWithLifecycle()
    val petImage by PetProfile.image.collectAsStateWithLifecycle()

    // ── 튜토리얼 ──
    // 처음이면 보호자 튜토리얼 (가족 연결 · 알림 · 채팅)
    val onboardingKey = "guardian:${user.uid}"
    var onboarded by remember(user.uid) { mutableStateOf(container.onboardingStore.isDone(onboardingKey)) }
    fun setOnboarded(done: Boolean) {
        container.onboardingStore.setDone(onboardingKey, done)
        onboarded = done
    }
    val family: @Composable () -> Unit = { FamilySection(homeVm, nameOf) }

    // ── 화면 ──
    if (!onboarded) {
        GuardianOnboardingScreen(linked = patientUid != null, family = family, onFinish = { setOnboarded(true) })
        return
    }
    GuardianModeHome { tab ->
        when (tab) {
            GuardianTab.FAMILY -> GuardianHomeScreen(vm = homeVm, nameOf = nameOf)
            GuardianTab.CHAT -> ChatScreen()
            GuardianTab.SETTINGS -> GuardianSettingsScreen(
                user = user,
                onEditName = onEditName,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
                pet = PetEditor(petName, petImage, editable = false),
                onReplayTutorial = { setOnboarded(false) },
                onReset = {
                    // 보호자 계정 초기화: 가족 연결 끊기 + 채팅 기록 지우기 + 처음 안내부터
                    homeState.patients.forEach(homeVm::leave)
                    ChatHub.clear(context)
                    setOnboarded(false)
                },
                family = family,
            )
        }
    }
}
