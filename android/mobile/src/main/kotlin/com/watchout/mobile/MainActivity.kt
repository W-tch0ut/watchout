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
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull
import com.watchout.mobile.profile.NameStore
import com.watchout.mobile.ui.GuardianOnboardingScreen
import com.watchout.mobile.ui.PetEditor
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.chat.GuardianRelay
import com.watchout.mobile.ui.FamilySection
import com.watchout.mobile.ui.BackupButtons
import com.watchout.mobile.ui.GuardianSettingsScreen
import com.watchout.mobile.ui.GuardianTab
import com.watchout.mobile.ui.GuardianModeHome
import com.watchout.mobile.ui.NameSetupScreen
import androidx.compose.runtime.CompositionLocalProvider
import com.watchout.mobile.ui.LocalShowAccountInHeader
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import com.watchout.mobile.chat.ChatHub
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.onboarding.OnboardingFacts
import com.watchout.mobile.ui.OnboardingScreen
import com.watchout.mobile.ui.SettingsScreen
import com.watchout.mobile.ui.ChatScreen
import com.watchout.mobile.ui.InviteStep
import com.watchout.mobile.car.WatchBridge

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
                    // 채팅 기록은 계정마다 따로 (#113)
                    LaunchedEffect(current.uid) { ChatHub.useAccount(this@MainActivity, current.uid) }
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

                    // 폰 모드를 워치에 알린다 (#113): 보호자 모드면 워치는 감지를 끄고 안내만 보여준다
                    LaunchedEffect(roleState.role) {
                        roleState.role?.let { WatchBridge.publishRole(this@MainActivity, it.firestoreValue) }
                    }

                    // 앱에서 쓰는 내 이름 (#113). 처음이면 정하게 하고, 정한 이름을 구글 계정 이름 대신 쓴다
                    var myName by remember(current.uid) { mutableStateOf(container.nameStore.get(current.uid)) }
                    val saveName: (String) -> Unit = { n ->
                        container.nameStore.set(current.uid, n)
                        myName = n
                    }
                    // 이 폰에 이름이 없으면 서버 프로필의 이름을 먼저 본다 (새 폰에서 로그인해도 다시 묻지 않게)
                    var nameChecked by remember(current.uid) { mutableStateOf(myName != null) }
                    LaunchedEffect(current.uid) {
                        if (myName == null) {
                            val remote = withTimeoutOrNull(5_000) { container.profileRepository.observeName(current.uid).first() }
                            remote?.let { NameStore.clean(it) }?.let(saveName)
                        }
                        nameChecked = true
                    }
                    val me = current.copy(displayName = myName ?: current.displayName)
                    // 이름을 서버 프로필에도 올려서 연결된 상대(보호자 ↔ 환자)가 이 이름으로 보게 한다 (#113)
                    LaunchedEffect(current.uid, myName) {
                        myName?.let { runCatching { container.profileRepository.setName(current.uid, it) } }
                    }
                    // 백업 불러오기·설정 (#110). 맨 처음 이름 화면에서도 백업을 불러올 수 있게 여기서 만든다
                    val settingsVm: SettingsViewModel = viewModel(
                        key = "settings:$sessionKey",
                        factory = SettingsViewModel.factory(current.uid, container.backupManager),
                    )
                    val settingsState by settingsVm.state.collectAsStateWithLifecycle()
                    // 백업에서 이름을 되살렸으면 다시 읽는다
                    LaunchedEffect(settingsState.message) { myName = container.nameStore.get(current.uid) }
                    // 상대가 앱에서 정한 이름 (없거나 못 읽으면 예전 이름)
                    val nameOf: @Composable (String, String) -> String = { uid, fallback ->
                        val live by remember(uid) { container.profileRepository.observeName(uid) }.collectAsStateWithLifecycle(null)
                        live ?: fallback
                    }

                    // 모드(역할)에 따라 화면을 고른다
                    when {
                        roleState.isLoading || !nameChecked -> LoadingScreen()
                        myName == null -> NameSetupScreen(
                            suggestion = current.displayName,
                            onSave = saveName,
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
                        // 보호자 모드: 🏠 가족(연결·알림) / 💬 채팅 / ⚙️ 설정. 계정·모드 바꾸기·로그아웃은 ⚙️ 설정에만 (#113)
                        roleState.role == UserRole.GUARDIAN -> CompositionLocalProvider(LocalShowAccountInHeader provides false) {
                            val homeVm: GuardianHomeViewModel = viewModel(
                                key = "home:$sessionKey",
                                factory = GuardianHomeViewModel.factory(
                                    uid = current.uid,
                                    guardianName = me.shownName,
                                    linkRepo = container.linkRepository,
                                    alertRepo = container.alertRepository,
                                ),
                            )
                            val homeState by homeVm.state.collectAsStateWithLifecycle()
                            val patientUid = homeState.patients.firstOrNull()?.uid
                            // 채팅은 연결된 가족(환자) 폰에 묻고, 로봇카 이름·사진은 가족이 정한 것을 따른다 (#113)
                            LaunchedEffect(patientUid, me.shownName) {
                                ChatHub.remote = patientUid?.let { ChatHub.RemoteTarget(it, current.uid, me.shownName) }
                                GuardianRelay.stopInbox()
                                PetProfile.follow(patientUid, container.profileRepository)
                            }
                            val guardianPet by PetProfile.name.collectAsStateWithLifecycle()
                            val guardianPetImage by PetProfile.image.collectAsStateWithLifecycle()
                            // 처음이면 보호자 튜토리얼 (가족 연결 · 알림 · 채팅)
                            var guardianOnboarded by remember(current.uid) {
                                mutableStateOf(container.onboardingStore.isDone("guardian:${current.uid}"))
                            }
                            val setGuardianOnboarded: (Boolean) -> Unit = {
                                container.onboardingStore.setDone("guardian:${current.uid}", it)
                                guardianOnboarded = it
                            }
                            if (!guardianOnboarded) {
                                GuardianOnboardingScreen(
                                    linked = patientUid != null,
                                    family = { FamilySection(homeVm, nameOf) },
                                    onFinish = { setGuardianOnboarded(true) },
                                )
                                return@CompositionLocalProvider
                            }
                            GuardianModeHome { tab ->
                                when (tab) {
                                    GuardianTab.FAMILY -> GuardianHomeScreen(
                                        vm = homeVm,
                                        user = me,
                                        onChangeMode = roleVm::startChange,
                                        onSignOut = onSignOut,
                                        nameOf = nameOf,
                                    )
                                    GuardianTab.CHAT -> ChatScreen(user = me, onChangeMode = roleVm::startChange, onSignOut = onSignOut)
                                    GuardianTab.SETTINGS -> GuardianSettingsScreen(
                                        user = me,
                                        onEditName = saveName,
                                        onChangeMode = roleVm::startChange,
                                        onSignOut = onSignOut,
                                        pet = PetEditor(guardianPet, guardianPetImage, editable = false),
                                        onReplayTutorial = { setGuardianOnboarded(false) },
                                        onReset = {
                                            // 보호자 계정 초기화: 가족 연결 끊기 + 채팅 기록 지우기 + 처음 안내부터
                                            homeState.patients.forEach(homeVm::leave)
                                            ChatHub.clear(this@MainActivity)
                                            setGuardianOnboarded(false)
                                        },
                                        family = { FamilySection(homeVm, nameOf) },
                                    )
                                }
                            }
                        }
                        // 본인(환자) 모드: 처음이면 튜토리얼, 아니면 탭. 계정·모드 바꾸기·로그아웃은 ⚙️ 설정에만
                        else -> CompositionLocalProvider(LocalShowAccountInHeader provides false) {
                            PatientMode(
                                container = container,
                                user = me,
                                sessionKey = sessionKey,
                                onEditName = saveName,
                                nameOf = nameOf,
                                onChangeMode = roleVm::startChange,
                                onSignOut = onSignOut,
                            )
                        }
                    }
                }
            }
        }
    }
}

/**
 * 본인(환자) 모드 (#110, #113). 튜토리얼을 아직 안 마쳤으면 [OnboardingScreen], 마쳤으면 [PatientHome] 탭.
 * 두 곳이 **같은 탭 화면과 같은 ViewModel**을 쓴다. 그래서 튜토리얼에서 등록한 것이 탭에 그대로 보인다.
 */
@Composable
private fun PatientMode(
    container: AppContainer,
    user: AppUser,
    sessionKey: String,
    onEditName: (String) -> Unit,
    nameOf: @Composable (String, String) -> String,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
) {
    var onboarded by remember(user.uid) { mutableStateOf(container.onboardingStore.isDone(user.uid)) }
    fun setOnboarded(done: Boolean) {
        container.onboardingStore.setDone(user.uid, done)
        onboarded = done
    }
    // 워치를 쓰는가 (#113). 안 쓰면 제스처 탭·단계를 숨기고 채팅으로 안내한다
    var usesWatch by remember(user.uid) { mutableStateOf(container.onboardingStore.usesWatch(user.uid)) }
    fun setUsesWatch(uses: Boolean) {
        container.onboardingStore.setUsesWatch(user.uid, uses)
        usesWatch = uses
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
    val context = LocalContext.current

    // 보호자 연락처 등록 + 초대·응급 알림 (#49·#50). 설정 안과 튜토리얼에서 연다
    // 보호자 연결(초대)·테스트 응급 알림 (#50). 보호자 화면과 튜토리얼 "보호자 앱 연결" 단계가 같이 쓴다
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
    val guardiansPage: @Composable () -> Unit = {
        GuardianScreen(vm = guardianVm, patientVm = patientVm, user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
    }
    val carPage: @Composable () -> Unit = {
        CarScreen(
            vm = viewModel(
                key = "car",
                factory = CarViewModel.factory(container.carFinder, container.carSession, container.watchRepository),
            ),
            user = user,
            onChangeMode = onChangeMode,
            onSignOut = onSignOut,
        )
    }
    // 설정에 보일 로봇카·워치 상태, 로봇카 정보
    val carLink by CarHub.link.collectAsStateWithLifecycle()
    var watchConnected by remember { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(Unit) {
        while (true) {
            watchConnected = container.watchRepository.isWatchConnected()
            kotlinx.coroutines.delay(5_000)
        }
    }
    val petName by PetProfile.name.collectAsStateWithLifecycle()
    val petImage by PetProfile.image.collectAsStateWithLifecycle()
    // 환자 모드: 채팅은 이 폰이 직접, 보호자 질문에 답하기, 로봇카 정보를 서버에도 (#113)
    LaunchedEffect(user.uid) {
        ChatHub.remote = null
        PetProfile.syncUp(context, user.uid, container.profileRepository)
    }
    LaunchedEffect(user.uid, user.shownName) {
        GuardianRelay.startInbox(context, user.uid, patientName = { user.shownName }, petName = { PetProfile.name.value })
    }

    val smsPage: @Composable () -> Unit = {
        SmsScreen(vm = smsVm, user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
    }

    val tabContent: @Composable (PatientTab) -> Unit = { tab ->
        when (tab) {
            // 🚗 탭: 로봇카 상태와 최근 기록 (연결·끊기는 ⚙️ 설정)
            PatientTab.CAR -> CarScreen(
                vm = viewModel(
                    key = "car",
                    factory = CarViewModel.factory(container.carFinder, container.carSession, container.watchRepository),
                ),
                user = user,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
                manage = false,
            )
            PatientTab.GESTURES -> GestureScreen(
                vm = viewModel(key = "gestures", factory = GestureViewModel.factory(container.watchRepository)),
                user = user,
                onChangeMode = onChangeMode,
                onSignOut = onSignOut,
            )
            PatientTab.GUARDIANS -> guardiansPage()
            PatientTab.SMS -> smsPage()
            PatientTab.CHAT -> ChatScreen(user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
            PatientTab.SETTINGS -> {
                // 보호자 연락처·응급 문자는 설정 안에서 연다 (아래 탭을 줄이려고)
                var page by rememberSaveable { mutableStateOf<String?>(null) }
                val sub = page?.let { PatientTab.valueOf(it) }
                if (sub != null) {
                    BackHandler { page = null }
                    Column(Modifier.fillMaxSize()) {
                        TextButton(onClick = { page = null }, modifier = Modifier.statusBarsPadding()) { Text("← 설정") }
                        Box(Modifier.weight(1f).consumeWindowInsets(WindowInsets.statusBars)) {
                            when (sub) {
                                PatientTab.GUARDIANS -> guardiansPage()
                                PatientTab.CAR -> carPage() // 연결·끊기
                                else -> smsPage()
                            }
                        }
                    }
                } else {
                    SettingsScreen(
                        vm = settingsVm,
                        user = user,
                        onEditName = onEditName,
                        onChangeMode = onChangeMode,
                        onSignOut = onSignOut,
                        guardianCount = guardians.size,
                        smsReady = savedSms.name.isNotBlank() && savedSms.address.isNotBlank(),
                        onOpenGuardians = { page = PatientTab.GUARDIANS.name },
                        onOpenSms = { page = PatientTab.SMS.name },
                        usesWatch = usesWatch != false,
                        onUsesWatch = ::setUsesWatch,
                        watchConnected = watchConnected,
                        carStatus = when (carLink.state) {
                            LinkState.CONNECTED -> "${carLink.car?.name} 연결됨" + carLink.message.takeIf { it.isNotBlank() }?.let { " · $it" }.orEmpty()
                            LinkState.CONNECTING -> "연결 중…"
                            LinkState.ERROR -> "연결 끊김 (다시 연결 중)"
                            LinkState.OFF -> "⚠ 연결 안 됨 · 눌러서 로봇카 찾기"
                        },
                        carConnected = carLink.state == LinkState.CONNECTED,
                        onOpenCar = { page = PatientTab.CAR.name },
                        pet = PetEditor(
                            name = petName,
                            image = petImage,
                            editable = true,
                            onRename = { PetProfile.setName(context, it, user.uid, container.profileRepository) },
                            onPhoto = { PetProfile.setPhoto(context, it, user.uid, container.profileRepository) },
                            onClearPhoto = { PetProfile.clearPhoto(context, user.uid, container.profileRepository) },
                        ),
                        onReplayTutorial = { setOnboarded(false) },
                        onResetDone = {
                            reloadSms()
                            patientVm.unlinkAll() // 보호자 앱 연결도 끊는다 (연락처만 지우면 보호자가 계속 알림을 볼 수 있다)
                            ChatHub.clear(context)
                            setOnboarded(false) // 초기화하면 처음 설정부터 다시
                        },
                    )
                }
            }
        }
    }

    // 백업을 불러오면 문자 화면도 새로 읽는다 (설정 탭·튜토리얼 첫 화면 어디서 불러오든)
    val settingsState by settingsVm.state.collectAsStateWithLifecycle()
    LaunchedEffect(settingsState.message) { if (settingsState.message != null) reloadSms() }

    if (!onboarded) {
        OnboardingScreen(
            facts = OnboardingFacts(
                guardianCount = guardians.size,
                savedSms = savedSms,
                usesWatch = usesWatch,
                carConnected = carLink.state == LinkState.CONNECTED,
            ),
            settingsVm = settingsVm,
            watch = container.watchRepository,
            onChooseWatch = ::setUsesWatch,
            linkContent = { InviteStep(guardians = guardians, patientVm = patientVm, nameOf = nameOf) },
            carSetup = carPage,
            onFinish = { setOnboarded(true) },
            content = tabContent,
        )
    } else {
        PatientHome(
            // 아래 탭: 로봇카(기록)·채팅·(워치를 쓰면) 제스처·설정. 로봇카 연결·보호자·문자·워치는 설정 안에 있다 (#113)
            tabs = listOf(PatientTab.CAR, PatientTab.CHAT, PatientTab.GESTURES, PatientTab.SETTINGS)
                .filter { it != PatientTab.GESTURES || usesWatch != false },
            content = tabContent,
        )
    }
}
