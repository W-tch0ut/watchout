// 본인(환자) 모드 화면 조립 (#110, #113, #139): ViewModel을 만들고 튜토리얼 / 로봇카 연결 화면 / 아래 탭 중 하나를 그린다.
// ⚙️ 설정 안의 하위 화면(보호자·로봇카·문자)과 설정 줄에 보일 로봇카 상태 글도 여기서 정한다.

package com.watchout.mobile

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
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.watchout.gesture.LinkState
import com.watchout.mobile.alert.TestPhoto
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.CarLinkState
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.gesture.GestureViewModel
import com.watchout.mobile.guardian.GuardianViewModel
import com.watchout.mobile.onboarding.OnboardingFacts
import com.watchout.mobile.patient.PatientViewModel
import com.watchout.mobile.sms.SmsViewModel
import com.watchout.mobile.ui.CarGate
import com.watchout.mobile.ui.CarRequiredScreen
import com.watchout.mobile.ui.CarScreen
import com.watchout.mobile.ui.ChatScreen
import com.watchout.mobile.ui.GestureScreen
import com.watchout.mobile.ui.GuardianScreen
import com.watchout.mobile.ui.InviteStep
import com.watchout.mobile.ui.LiveWatchFrame
import com.watchout.mobile.ui.OnboardingScreen
import com.watchout.mobile.ui.PatientHome
import com.watchout.mobile.ui.PatientTab
import com.watchout.mobile.ui.PetEditor
import com.watchout.mobile.ui.SettingsScreen
import com.watchout.mobile.ui.SmsScreen
import com.watchout.mobile.ui.TabGate
import com.watchout.mobile.ui.WatchConnectScreen
import kotlinx.coroutines.delay

/** ⚙️ 설정 안에서 여는 화면 (#113). 아래 탭을 줄이려고 설정 안에 넣었다 */
private enum class SettingsPage { GUARDIANS, CAR, SMS }

/** 워치가 연결돼 있는지 다시 확인하는 간격 */
private const val WATCH_CHECK_MS = 5_000L

/**
 * 본인(환자) 모드 (#110, #113). 튜토리얼을 아직 안 마쳤으면 [OnboardingScreen], 마쳤으면 [PatientHome] 탭.
 * 두 곳이 **같은 탭 화면과 같은 ViewModel**을 쓴다. 그래서 튜토리얼에서 등록한 것이 탭에 그대로 보인다.
 *
 * 아래 탭: 🚗 로봇카(기록)·💬 채팅·(워치를 쓰면) ✋ 제스처·⚙️ 설정. 로봇카 연결·보호자·문자·워치는 설정 안에 있다.
 */
@Composable
fun PatientMode(
    container: AppContainer,
    user: AppUser,
    sessionKey: String,
    onEditName: (String) -> Unit,
    nameOf: NameOf,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
) {
    val context = LocalContext.current

    // ── 튜토리얼 · 워치 사용 ──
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

    // ── ViewModel ──
    val myName by rememberUpdatedState(user.shownName)
    val guardianVm: GuardianViewModel = viewModel(
        key = "guardians:$sessionKey",
        factory = GuardianViewModel.factory(user.uid, container.guardianRepository),
    )
    val smsVm: SmsViewModel = viewModel(key = "sms:$sessionKey", factory = SmsViewModel.factory(container.smsSettingsStore))
    val settingsVm: SettingsViewModel = viewModel(
        key = "settings:$sessionKey",
        factory = SettingsViewModel.factory(user.uid, container.backupManager),
    )
    // 보호자 연결(초대)·테스트 응급 알림 (#50). 보호자 화면과 튜토리얼 "보호자 앱 연결" 단계가 같이 쓴다
    val patientVm: PatientViewModel = viewModel(
        key = "patient:$sessionKey",
        factory = PatientViewModel.factory(
            uid = user.uid,
            patientName = { myName },
            linkRepo = container.linkRepository,
            alertRepo = container.alertRepository,
            sms = container.smsSender,
            testPhoto = TestPhoto::create,
        ),
    )
    val carVm: CarViewModel = viewModel(key = "car", factory = CarViewModel.factory(container.carFinder, container.carSession))

    val guardians by guardianVm.guardians.collectAsStateWithLifecycle()
    val smsState by smsVm.state.collectAsStateWithLifecycle()
    // 저장된 문자 내용 (화면에서 고치는 중인 값이 아니라). 저장할 때마다 다시 읽는다
    val savedSms = remember(smsState.saved, smsState.dirty) { container.smsSettingsStore.load() }
    // 백업을 불러오면 문자 화면도 새로 읽는다 (설정 탭·튜토리얼 첫 화면 어디서 불러오든)
    val settingsState by settingsVm.state.collectAsStateWithLifecycle()
    LaunchedEffect(settingsState.message) { if (settingsState.message != null) smsVm.reload() }

    // ── 로봇카 · 워치 연결 상태 ──
    // 설정에 보일 로봇카·워치 상태, 로봇카 정보
    val carLink by CarHub.link.collectAsStateWithLifecycle()
    // 로봇카를 고른 뒤 한 번이라도 연결됐나 (#139 CarGate). 연결을 끊으면(OFF) 처음부터
    var carEverConnected by rememberSaveable { mutableStateOf(carLink.state == LinkState.CONNECTED) }
    LaunchedEffect(carLink.state) {
        when (carLink.state) {
            LinkState.CONNECTED -> carEverConnected = true
            LinkState.OFF -> carEverConnected = false
            else -> Unit
        }
    }
    val devMode by DevMode.on.collectAsStateWithLifecycle()
    var watchConnected by remember { mutableStateOf<Boolean?>(null) }
    // 늘리면 바로 다시 확인한다 (워치 연결하기 화면의 [연결 다시 확인], #139)
    var watchCheck by remember { mutableIntStateOf(0) }
    // 화면이 보이는 동안만 확인한다 (#216: 앱을 뒤로 보내도 5초마다 블루투스를 묻던 것을 멈춘다)
    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(watchCheck, lifecycleOwner) {
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                watchConnected = container.watchRepository.isWatchConnected()
                delay(WATCH_CHECK_MS)
            }
        }
    }
    val petName by PetProfile.name.collectAsStateWithLifecycle()
    val petImage by PetProfile.image.collectAsStateWithLifecycle()

    // 채팅을 이 폰이 직접 하기, 보호자 질문에 답하기, 로봇카 정보를 서버와 맞추기는 화면이 아니라
    // 앱 수준 세션(AccountSession, #216)이 계정·모드를 보고 켜고 끈다

    // ── 화면 ──
    val guardiansPage: @Composable () -> Unit = { GuardianScreen(vm = guardianVm, patientVm = patientVm) }
    val carPage: @Composable () -> Unit = { CarScreen(vm = carVm) } // 연결·끊기
    val smsPage: @Composable () -> Unit = { SmsScreen(vm = smsVm) }

    val tabContent: @Composable (PatientTab) -> Unit = { tab ->
        when (tab) {
            // 🚗 탭: 로봇카 상태와 최근 기록 (연결·끊기는 ⚙️ 설정)
            PatientTab.CAR -> CarScreen(vm = carVm, manage = false)
            PatientTab.GESTURES -> GestureScreen(
                vm = viewModel(key = "gestures", factory = GestureViewModel.factory(container.watchRepository)),
            )
            PatientTab.GUARDIANS -> guardiansPage()
            PatientTab.SMS -> smsPage()
            PatientTab.CHAT -> ChatScreen()
            PatientTab.SETTINGS -> {
                var page by rememberSaveable { mutableStateOf<SettingsPage?>(null) }
                val sub = page
                if (sub != null) {
                    SettingsSubPage(onBack = { page = null }) {
                        when (sub) {
                            SettingsPage.GUARDIANS -> guardiansPage()
                            SettingsPage.CAR -> carPage()
                            SettingsPage.SMS -> smsPage()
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
                        onOpenGuardians = { page = SettingsPage.GUARDIANS },
                        onOpenSms = { page = SettingsPage.SMS },
                        usesWatch = usesWatch != false,
                        onUsesWatch = ::setUsesWatch,
                        watchConnected = watchConnected,
                        carStatus = settingsCarStatus(carLink),
                        carConnected = carLink.state == LinkState.CONNECTED,
                        onOpenCar = { page = SettingsPage.CAR },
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
                            smsVm.reload()
                            patientVm.unlinkAll() // 보호자 앱 연결도 끊는다 (연락처만 지우면 보호자가 계속 알림을 볼 수 있다)
                            ChatHub.clear()
                            setOnboarded(false) // 초기화하면 처음 설정부터 다시
                        },
                    )
                }
            }
        }
    }

    // ── 튜토리얼 / 로봇카 연결 화면 / 아래 탭 ──
    // 보호자가 로봇카 카메라로 보는 동안 맨 위에 "👀 ○○님이 보고 있어요" 띠 (#200)
    LiveWatchFrame(patientUid = user.uid, observer = container.liveWatch) {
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
        } else if (CarGate.blocks(carLink.state, carEverConnected, devMode)) {
            // 로봇카가 연결되기 전에는 탭 없이 이 화면만 (#139). 닫을 수 없다. 개발자 모드면 건너뛴다 (데모카).
            // 단, ⚙️ 설정만은 원래 자리(아래 탭 맨 오른쪽)에서 들어갈 수 있다 (보호자 연락처·응급 문자·로그아웃 등).
            // 🚗·💬·✋ 탭은 연결해야 보인다
            PatientHome(tabs = listOf(PatientTab.CAR, PatientTab.SETTINGS)) { tab ->
                if (tab == PatientTab.SETTINGS) tabContent(tab) else CarRequiredScreen(vm = carVm)
            }
        } else {
            PatientHome(
                tabs = listOf(PatientTab.CAR, PatientTab.CHAT, PatientTab.GESTURES, PatientTab.SETTINGS)
                    .filter { it != PatientTab.GESTURES || usesWatch != false },
                // ✋ 탭인데 워치가 없으면 워치 연결하기 화면 (#139). 튜토리얼 안에서는 막지 않는다 (단계마다 따로 안내)
                content = { tab ->
                    when (TabGate.of(tab, watchConnected)) {
                        TabGate.CONNECT_WATCH -> WatchConnectScreen(
                            onCheck = { watchCheck++ },
                            onHideTab = { setUsesWatch(false) },
                        )
                        TabGate.NONE -> tabContent(tab)
                    }
                },
            )
        }
    }
}

// ── 내부 도움 함수 ──

/** ⚙️ 설정 안 하위 화면 틀: 맨 위 [← 설정] 버튼(뒤로 가기와 같음) 아래에 [content] */
@Composable
private fun SettingsSubPage(onBack: () -> Unit, content: @Composable () -> Unit) {
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize()) {
        TextButton(onClick = onBack, modifier = Modifier.statusBarsPadding()) { Text("← 설정") }
        Box(Modifier.weight(1f).consumeWindowInsets(WindowInsets.statusBars)) { content() }
    }
}

/** ⚙️ 설정의 🚗 로봇카 줄에 보일 상태 */
private fun settingsCarStatus(link: CarLinkState): String = when (link.state) {
    LinkState.CONNECTED -> "${link.car?.name} 연결됨" + link.message.takeIf { it.isNotBlank() }?.let { " · $it" }.orEmpty()
    LinkState.CONNECTING -> "연결 중…"
    LinkState.ERROR -> "연결 끊김 (다시 연결 중)"
    LinkState.OFF -> "⚠ 연결 안 됨 · 눌러서 로봇카 찾기"
}
