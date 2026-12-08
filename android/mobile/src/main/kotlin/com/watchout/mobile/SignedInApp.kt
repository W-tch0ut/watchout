// 로그인한 뒤의 화면 흐름 (#113): 이름 정하기 → 모드 고르기 → 본인([PatientMode]) / 보호자([GuardianMode]).
// 계정마다 한 번 하는 일(채팅 기록 열기·푸시 주소·이름 맞추기)과 로그아웃 정리, 앱 이름 상태([AppNameState]).

package com.watchout.mobile

import androidx.activity.ComponentActivity
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.car.WatchBridge
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.GuardianRelay
import com.watchout.mobile.profile.NameStore
import com.watchout.mobile.profile.RoleViewModel
import com.watchout.mobile.profile.UserRole
import com.watchout.mobile.ui.BackupButtons
import com.watchout.mobile.ui.LoadingScreen
import com.watchout.mobile.ui.NameSetupScreen
import com.watchout.mobile.ui.RoleSelectScreen
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** 상대(보호자 ↔ 환자)가 앱에서 정한 이름을 읽는 함수. (uid, 못 읽었을 때 쓸 이름) → 이름 */
typealias NameOf = @Composable (uid: String, fallback: String) -> String

/**
 * 로그인한 뒤의 화면 (#113): 이름 정하기 → 모드 고르기 → [PatientMode] / [GuardianMode].
 * 계정마다 한 번만 하는 일(채팅 기록 열기, 푸시 주소 저장, 이름 맞추기)과 로그아웃 정리도 여기서 한다.
 *
 * @param sessionKey 로그인할 때마다 바뀌는 값. ViewModel 이름표에 넣는다
 */
@Composable
fun SignedInApp(container: AppContainer, activity: ComponentActivity, current: AppUser, sessionKey: String) {
    val scope = rememberCoroutineScope()

    // ── 계정마다 한 번 ──

    // 채팅 기록은 계정마다 따로 (#113)
    LaunchedEffect(current.uid) { ChatHub.useAccount(activity, current.uid) }
    // 가족 응급 푸시(#77): 로그인한 계정 아래에 이 폰의 푸시 주소를 저장한다
    LaunchedEffect(current.uid) { container.pushRegistrar.register(current.uid) }

    // ── 로그아웃 ──
    val onSignOut: () -> Unit = {
        // 이 계정으로 돌던 것을 멈춘다 (같은 계정으로 다시 로그인해도 새로 시작하게)
        GuardianRelay.stopInbox()
        ChatHub.remote = null
        scope.launch {
            // 로그아웃 전에 푸시 주소를 지운다 (로그아웃한 폰으로 가족 알림이 가지 않게)
            container.pushRegistrar.unregister(current.uid)
            container.googleSignIn.clearState(activity)
            container.authRepository.signOut()
        }
    }

    // ── 모드 · 설정 · 이름 상태 ──
    val roleVm: RoleViewModel = viewModel(
        key = "role:$sessionKey",
        factory = RoleViewModel.factory(current.uid, container.profileRepository),
    )
    val roleState by roleVm.state.collectAsStateWithLifecycle()

    // 폰 모드를 워치에 알린다 (#113): 보호자 모드면 워치는 감지를 끄고 안내만 보여준다
    LaunchedEffect(roleState.role) {
        roleState.role?.let { WatchBridge.publishRole(activity, it.firestoreValue) }
    }

    // 백업 불러오기·설정 (#110). 맨 처음 이름 화면에서도 백업을 불러올 수 있게 여기서 만든다
    val settingsVm: SettingsViewModel = viewModel(
        key = "settings:$sessionKey",
        factory = SettingsViewModel.factory(current.uid, container.backupManager),
    )
    val settingsState by settingsVm.state.collectAsStateWithLifecycle()

    val name = rememberAppName(container, current.uid)
    // 백업에서 이름을 되살렸으면 다시 읽는다
    LaunchedEffect(settingsState.message) { name.reload() }
    val me = current.copy(displayName = name.value ?: current.displayName)

    // 상대가 앱에서 정한 이름 (없거나 못 읽으면 예전 이름)
    val nameOf: NameOf = { uid, fallback ->
        val live by remember(uid) { container.profileRepository.observeName(uid) }.collectAsStateWithLifecycle(null)
        live ?: fallback
    }

    // ── 화면 고르기 ──
    when {
        roleState.isLoading || !name.checked -> LoadingScreen()
        name.value == null -> NameSetupScreen(
            suggestion = current.displayName,
            onSave = name::save,
            importContent = { BackupButtons(settingsVm, allowExport = false) },
        )
        roleState.showSelect -> RoleSelectScreen(
            current = roleState.role,
            isSaving = roleState.isSaving,
            error = roleState.error,
            canCancel = roleState.canCancel,
            onChoose = roleVm::choose,
            onCancel = roleVm::cancelChange,
            onSignOut = onSignOut,
        )
        roleState.role == UserRole.GUARDIAN -> GuardianMode(
            container = container,
            user = me,
            sessionKey = sessionKey,
            onEditName = name::save,
            nameOf = nameOf,
            onChangeMode = roleVm::startChange,
            onSignOut = onSignOut,
        )
        else -> PatientMode(
            container = container,
            user = me,
            sessionKey = sessionKey,
            onEditName = name::save,
            nameOf = nameOf,
            onChangeMode = roleVm::startChange,
            onSignOut = onSignOut,
        )
    }
}

// ── 앱 이름 상태 ──

/** 서버 이름을 기다리는 최대 시간. 넘으면 이름 화면을 띄운다 */
private const val REMOTE_NAME_WAIT_MS = 5_000L

/**
 * 앱에서 쓰는 내 이름 (#113). 구글 계정 이름 대신 사용자가 정한다.
 * 폰에 없으면 서버 프로필의 이름을 먼저 보고(새 폰에서 로그인해도 다시 묻지 않게), 정한 이름은 서버에도 올린다
 * (연결된 상대가 이 이름으로 보게).
 */
class AppNameState internal constructor(private val container: AppContainer, private val uid: String) {
    /** 정한 이름. 아직 없으면 null */
    var value by mutableStateOf(container.nameStore.get(uid))
        private set

    /** 서버 이름까지 확인했는가 (그 전에는 이름 화면을 띄우지 않는다) */
    var checked by mutableStateOf(value != null)
        internal set

    fun save(name: String) {
        container.nameStore.set(uid, name)
        value = name
    }

    /** 폰에 저장된 이름을 다시 읽는다 (백업을 불러온 뒤) */
    fun reload() {
        value = container.nameStore.get(uid)
    }
}

/** [AppNameState]를 만들고, 폰에 없으면 서버 이름을 받아 오고, 정한 이름은 서버에도 올린다 */
@Composable
private fun rememberAppName(container: AppContainer, uid: String): AppNameState {
    val state = remember(uid) { AppNameState(container, uid) }
    LaunchedEffect(uid) {
        if (state.value == null) {
            val remote = withTimeoutOrNull(REMOTE_NAME_WAIT_MS) { container.profileRepository.observeName(uid).first() }
            remote?.let { NameStore.clean(it) }?.let(state::save)
        }
        state.checked = true
    }
    LaunchedEffect(uid, state.value) {
        state.value?.let { runCatching { container.profileRepository.setName(uid, it) } }
    }
    return state
}
