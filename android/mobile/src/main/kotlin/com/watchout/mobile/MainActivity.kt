package com.watchout.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.watchout.mobile.alert.TestPhoto
import com.watchout.mobile.auth.LoginViewModel
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.gesture.GestureViewModel
import com.watchout.mobile.ui.GestureScreen
import com.watchout.mobile.sms.SmsViewModel
import com.watchout.mobile.ui.CarScreen
import com.watchout.mobile.ui.PatientHome
import com.watchout.mobile.ui.PatientTab
import com.watchout.mobile.ui.SmsScreen
import com.watchout.mobile.family.GuardianHomeViewModel
import com.watchout.mobile.guardian.GuardianViewModel
import com.watchout.mobile.patient.PatientViewModel
import com.watchout.mobile.profile.RoleViewModel
import com.watchout.mobile.profile.UserRole
import com.watchout.mobile.ui.GuardianHomeScreen
import com.watchout.mobile.ui.GuardianScreen
import com.watchout.mobile.ui.LoadingScreen
import com.watchout.mobile.ui.LoginScreen
import com.watchout.mobile.ui.RoleSelectScreen
import kotlinx.coroutines.launch
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.onboarding.OnboardingFacts
import com.watchout.mobile.ui.OnboardingScreen
import com.watchout.mobile.ui.SettingsScreen

/**
 * 폰 앱의 유일한 화면(Activity).
 *
 * 로그인 상태를 보고 어떤 화면을 그릴지 정한다.
 *   로그아웃 상태          → LoginScreen
 *   로그인, 모드 안 고름   → RoleSelectScreen (본인 / 보호자)
 *   본인(환자) 모드        → PatientHome 탭: CarScreen(로봇카 연결, #42) / GestureScreen(내 제스처, #42)
 *                            / GuardianScreen(보호자 연락처 + 초대·응급 알림, #49·#50) / SmsScreen(응급 문자 내용, #42)
 *                            / SettingsScreen(백업·초기화, #110). 처음이면 OnboardingScreen(튜토리얼, #110)이 먼저
 *   보호자 모드            → GuardianHomeScreen (연결된 가족·받은 알림, #50)
 * 로그인·로그아웃하면 currentUser가 바뀌고, 화면이 자동으로 바뀐다.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as WatchOutApp).container

        setContent {
            MaterialTheme {
                val user by container.authRepository.currentUser.collectAsStateWithLifecycle()
                val scope = rememberCoroutineScope()
                val current = user

                // 로그아웃할 때마다 1씩 늘어나는 번호. 화면을 돌려도(rememberSaveable) 유지된다.
                // 연락처 ViewModel의 이름표(key)에 넣어서, 다시 로그인하면 항상 새 ViewModel을 만든다.
                // (같은 계정이라도 로그아웃 때 끊긴 Firestore 실시간 연결을 다시 쓰지 않게)
                var signOutCount by rememberSaveable { mutableIntStateOf(0) }
                LaunchedEffect(current == null) {
                    if (current == null) signOutCount++
                }

                if (current == null) {
                    val vm: LoginViewModel = viewModel(factory = LoginViewModel.factory(container.authRepository))
                    LoginScreen(
                        vm = vm,
                        onGoogleClick = {
                            vm.signInWithGoogle { container.googleSignIn.requestIdToken(this@MainActivity) }
                        },
                    )
                } else {
                    // key = uid + 로그아웃 횟수: 다른 계정이든 같은 계정이든 다시 로그인하면 새 ViewModel
                    val sessionKey = "${current.uid}#$signOutCount"
                    // 가족 응급 푸시(#77): 로그인한 계정 아래에 이 폰의 푸시 주소를 저장한다
                    LaunchedEffect(current.uid) { container.pushRegistrar.register(current.uid) }
                    val onSignOut: () -> Unit = {
                        scope.launch {
                            // 로그아웃 전에 푸시 주소를 지운다 (로그아웃한 폰으로 가족 알림이 가지 않게)
                            container.pushRegistrar.unregister(current.uid)
                            container.googleSignIn.clearState(this@MainActivity)
                            container.authRepository.signOut()
                        }
                    }
                    val roleVm: RoleViewModel = viewModel(
                        key = "role:$sessionKey",
                        factory = RoleViewModel.factory(current.uid, container.profileRepository),
                    )
                    val roleState by roleVm.state.collectAsStateWithLifecycle()

                    // 모드(역할)에 따라 화면을 고른다
                    when {
                        roleState.isLoading -> LoadingScreen()
                        roleState.showSelect -> RoleSelectScreen(
                            current = roleState.role,
                            isSaving = roleState.isSaving,
                            error = roleState.error,
                            canCancel = roleState.canCancel,
                            onChoose = roleVm::choose,
                            onCancel = roleVm::cancelChange,
                            onSignOut = onSignOut,
                        )
                        roleState.role == UserRole.GUARDIAN -> { // 보호자 모드: 연결된 가족·받은 알림
                            val homeVm: GuardianHomeViewModel = viewModel(
                                key = "home:$sessionKey",
                                factory = GuardianHomeViewModel.factory(
                                    uid = current.uid,
                                    guardianName = current.shownName,
                                    linkRepo = container.linkRepository,
                                    alertRepo = container.alertRepository,
                                ),
                            )
                            GuardianHomeScreen(
                                vm = homeVm,
                                user = current,
                                onChangeMode = roleVm::startChange,
                                onSignOut = onSignOut,
                            )
                        }
                        else -> PatientMode( // 본인(환자) 모드: 처음이면 튜토리얼, 아니면 탭
                            container = container,
                            user = current,
                            sessionKey = sessionKey,
                            onChangeMode = roleVm::startChange,
                            onSignOut = onSignOut,
                        )
                    }
                }
            }
        }
    }
}

/**
 * 본인(환자) 모드 (#110). 튜토리얼을 아직 안 마쳤으면 [OnboardingScreen], 마쳤으면 [PatientHome] 탭.
 * 두 곳이 **같은 탭 화면과 같은 ViewModel**을 쓴다. 그래서 튜토리얼에서 등록한 것이 탭에 그대로 보인다.
 */
@Composable
private fun PatientMode(
    container: AppContainer,
    user: AppUser,
    sessionKey: String,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
) {
    var onboarded by remember(user.uid) { mutableStateOf(container.onboardingStore.isDone(user.uid)) }
    fun setOnboarded(done: Boolean) {
        container.onboardingStore.setDone(user.uid, done)
        onboarded = done
    }

    val guardianVm: GuardianViewModel = viewModel(
        key = "guardians:$sessionKey",
        factory = GuardianViewModel.factory(user.uid, container.guardianRepository),
    )
    val smsVm: SmsViewModel = viewModel(key = "sms:$sessionKey", factory = SmsViewModel.factory(container.smsSettingsStore))
    val settingsVm: SettingsViewModel = viewModel(
        key = "settings:$sessionKey",
        factory = SettingsViewModel.factory(user.uid, container.backupManager),
    )
    val guardians by guardianVm.guardians.collectAsStateWithLifecycle()
    val smsState by smsVm.state.collectAsStateWithLifecycle()
    // 저장된 문자 내용 (화면에서 고치는 중인 값이 아니라). 저장할 때마다 다시 읽는다
    val savedSms = remember(smsState.saved, smsState.dirty) { container.smsSettingsStore.load() }
    // 백업을 불러오거나 초기화하면 문자 화면도 새 내용을 다시 읽는다
    val reloadSms = { smsVm.reload() }

    val tabContent: @Composable (PatientTab) -> Unit = { tab ->
        when (tab) {
            PatientTab.CAR -> CarScreen(
                vm = viewModel(
                    key = "car",
                    factory = CarViewModel.factory(container.carFinder, container.carSession, container.watchRepository),
                ),
                user = user,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
            )
            PatientTab.GESTURES -> GestureScreen(
                vm = viewModel(key = "gestures", factory = GestureViewModel.factory(container.watchRepository)),
                user = user,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
            )
            PatientTab.GUARDIANS -> { // 보호자 연락처 등록 + 초대·응급 알림 (#49·#50)
                val patientVm: PatientViewModel = viewModel(
                    key = "patient:$sessionKey",
                    factory = PatientViewModel.factory(
                        uid = user.uid,
                        patientName = user.shownName,
                        linkRepo = container.linkRepository,
                        alertRepo = container.alertRepository,
                        sms = container.smsSender,
                        testPhoto = TestPhoto::create,
                    ),
                )
                GuardianScreen(vm = guardianVm, patientVm = patientVm, user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
            }
            PatientTab.SMS -> SmsScreen(vm = smsVm, user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
            PatientTab.SETTINGS -> SettingsScreen(
                vm = settingsVm,
                user = user,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
                onReplayTutorial = { setOnboarded(false) },
                onResetDone = {
                    reloadSms()
                    setOnboarded(false) // 초기화하면 처음 설정부터 다시
                },
            )
        }
    }

    // 백업을 불러오면 문자 화면도 새로 읽는다 (설정 탭·튜토리얼 첫 화면 어디서 불러오든)
    val settingsState by settingsVm.state.collectAsStateWithLifecycle()
    LaunchedEffect(settingsState.message) { if (settingsState.message != null) reloadSms() }

    if (!onboarded) {
        OnboardingScreen(
            facts = OnboardingFacts(guardianCount = guardians.size, savedSms = savedSms),
            settingsVm = settingsVm,
            onFinish = { setOnboarded(true) },
            content = tabContent,
        )
    } else {
        PatientHome(content = tabContent)
    }
}
