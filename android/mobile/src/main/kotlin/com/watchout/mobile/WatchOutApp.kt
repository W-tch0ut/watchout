// 앱 시작점(Application)과 앱 전체가 함께 쓰는 부품 보관함([AppContainer]).
// 저장소·로봇카·워치·문자·푸시·백업 부품을 한 번만 만들어 모든 화면이 나눠 쓴다 (#42, #77, #78, #110, #113).

package com.watchout.mobile

import com.watchout.mobile.activity.FirestoreActivityRepository
import com.watchout.mobile.activity.ActivityRepository
import com.watchout.mobile.activity.ActivityRecorder
import android.app.Application
import android.content.Context
import android.util.Log
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.messaging.FirebaseMessaging
import com.watchout.command.RobotCommand
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.LinkState
import com.watchout.mobile.alert.AlertRepository
import com.watchout.mobile.alert.FirestoreAlertRepository
import com.watchout.mobile.auth.AuthRepository
import com.watchout.mobile.auth.FirebaseAuthRepository
import com.watchout.mobile.auth.GoogleSignInHelper
import com.watchout.mobile.backup.BackupManager
import com.watchout.mobile.backup.WatchGestureTransfer
import com.watchout.mobile.car.CarFinder
import com.watchout.mobile.car.CarConnectionService
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.CarSession
import com.watchout.mobile.car.DataLayerWatchRepository
import com.watchout.mobile.car.ForwardResult
import com.watchout.mobile.car.LastCarStore
import com.watchout.mobile.car.PrefsLastCarStore
import com.watchout.mobile.car.ServiceCarSession
import com.watchout.mobile.car.WatchRepository
import com.watchout.mobile.car.WifiCarFinder
import com.watchout.mobile.chat.ChatCloudStore
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.ChatRoom
import com.watchout.mobile.chat.CloudCaller
import com.watchout.mobile.chat.FirebaseCloudCaller
import com.watchout.mobile.chat.FirestoreChatCloud
import com.watchout.mobile.chat.FirestoreGuardianChats
import com.watchout.mobile.chat.GuardianRelay
import com.watchout.mobile.chat.StatusReport
import com.watchout.mobile.chat.VoiceRecorder
import com.watchout.mobile.emergency.FallAlarm
import com.watchout.mobile.emergency.FallAlarmActions
import com.watchout.mobile.emergency.GoHomeAfterCheck
import com.watchout.mobile.emergency.FallRouter
import com.watchout.mobile.emergency.RobotFallHandler
import com.watchout.mobile.emergency.SituationCloseWatch
import com.watchout.mobile.guardian.FirestoreGuardianRepository
import com.watchout.mobile.guardian.GuardianRepository
import com.watchout.mobile.link.FirestoreLinkRepository
import com.watchout.mobile.link.LinkRepository
import com.watchout.mobile.onboarding.OnboardingStore
import com.watchout.mobile.onboarding.PrefsOnboardingStore
import com.watchout.mobile.profile.FirestoreProfileRepository
import com.watchout.mobile.profile.NameStore
import com.watchout.mobile.profile.PrefsNameStore
import com.watchout.mobile.profile.ProfileRepository
import com.watchout.mobile.push.FirestorePushTokenRepository
import com.watchout.mobile.push.PushRegistrar
import com.watchout.mobile.session.AccountSession
import com.watchout.mobile.session.AppSessionTargets
import com.watchout.mobile.sms.AndroidSmsSender
import com.watchout.mobile.sms.PrefsSmsSettingsStore
import com.watchout.mobile.sms.SmsSender
import com.watchout.mobile.sms.SmsSettingsStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import com.watchout.mobile.video.CarVideoAuth
import com.watchout.mobile.video.LiveWatchObserver
import com.watchout.mobile.video.VideoFirebase
import com.watchout.mobile.video.fetchCarVideoToken
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.tasks.await

/**
 * 앱 전체에서 함께 쓰는 부품 보관함.
 * 저장소를 한 번만 만들어 모든 화면이 같은 것을 쓰게 한다.
 * (by lazy: 처음 쓸 때 만든다)
 */
class AppContainer(context: Context) {
    private val appContext: Context = context.applicationContext

    // ── 계정 · 보호자 · 연결 · 알림 (Firebase) ──
    val authRepository: AuthRepository by lazy { FirebaseAuthRepository(FirebaseAuth.getInstance()) }
    val guardianRepository: GuardianRepository by lazy {
        FirestoreGuardianRepository(FirebaseFirestore.getInstance())
    }
    val profileRepository: ProfileRepository by lazy {
        FirestoreProfileRepository(FirebaseFirestore.getInstance())
    }
    val linkRepository: LinkRepository by lazy { FirestoreLinkRepository(FirebaseFirestore.getInstance()) }
    val alertRepository: AlertRepository by lazy { FirestoreAlertRepository(FirebaseFirestore.getInstance()) }

    /** 로봇카 활동 기록 (#302): 환자 폰이 보낸 명령을 보호자가 본다 */
    val activityRepository: ActivityRepository by lazy { FirestoreActivityRepository(FirebaseFirestore.getInstance()) }
    val activityRecorder: ActivityRecorder by lazy {
        ActivityRecorder(
            repo = activityRepository,
            currentUid = { authRepository.currentUser.value?.uid },
            scope = CoroutineScope(SupervisorJob() + Dispatchers.IO),
        )
    }
    val googleSignIn: GoogleSignInHelper by lazy { GoogleSignInHelper(context.applicationContext) }

    // ── 로봇카 · 워치 ──
    // 로봇카 찾기(Wi-Fi)·워치 연결(Data Layer) (#42 데모)
    val carFinder: CarFinder by lazy { WifiCarFinder(context.applicationContext) }
    val watchRepository: WatchRepository by lazy { DataLayerWatchRepository(context.applicationContext) }
    val carSession: CarSession by lazy { ServiceCarSession(context.applicationContext) }

    // 마지막으로 연결한 로봇카: 서비스가 죽었다 살아나거나 폰을 다시 켜면 다시 붙는다 (#216)
    val lastCarStore: LastCarStore by lazy { PrefsLastCarStore(context.applicationContext) }

    // ── 응급 문자 ──
    val smsSender: SmsSender by lazy { AndroidSmsSender(context) }
    // 계정마다 따로 (#257): 다른 환자로 로그인하면 앞사람 주소·약이 문자에 들어가지 않게
    val smsSettingsStore: SmsSettingsStore by lazy {
        PrefsSmsSettingsStore(context.applicationContext) { authRepository.currentUser.value?.uid }
    }

    // ── 가족 응급 푸시 ──
    // 가족 응급 푸시(#77): 로그인하면 이 폰의 푸시 주소(FCM 토큰)를 내 계정 아래에 저장한다.
    // google-services.json이 없는 빌드에서는 토큰을 못 받아서(null) 아무것도 안 한다.
    val pushRegistrar: PushRegistrar by lazy {
        PushRegistrar(
            tokens = FirestorePushTokenRepository(FirebaseFirestore.getInstance()),
            currentToken = { FirebaseMessaging.getInstance().token.await() },
        )
    }

    // ── 내 이름 · 튜토리얼 · 백업 ──
    // 앱에서 쓰는 내 이름 (#113, 구글 계정 이름 대신)
    val nameStore: NameStore by lazy { PrefsNameStore(context.applicationContext) }

    // 첫 실행 튜토리얼·백업·계정 초기화 (#110)
    val onboardingStore: OnboardingStore by lazy { PrefsOnboardingStore(context.applicationContext) }
    val backupManager: BackupManager by lazy {
        BackupManager(guardianRepository, smsSettingsStore, WatchGestureTransfer(context.applicationContext), names = nameStore)
    }

    // ── 응급 처리 ──
    // 로봇카가 쓰러짐을 확정하면 보호자 앱 알림 + 문자 + 119 시뮬레이션 (#78)
    val robotFallHandler: RobotFallHandler by lazy {
        RobotFallHandler(
            currentUid = { authRepository.currentUser.value?.uid },
            loadGuardians = { uid -> guardianRepository.observe(uid).first() },
            alertRepo = alertRepository,
            sms = smsSender,
            settings = smsSettingsStore,
        )
    }

    // 낙상 의심·결과의 길잡이: 보러 오기 기다리기, 폰 알림·워치 결과 문구 (#141·#216). 서비스가 꺼져 있어도 쓴다
    val fallRouter: FallRouter by lazy { FallRouter(robotFallHandler) }

    /** 보호자 [상황 종료]·[직접 신고]를 로봇카에 한 번만 전한다 (#275). 앱에 하나라 서비스가 다시 켜져도 이어진다 */
    val situationCloseWatch: SituationCloseWatch by lazy { SituationCloseWatch() }

    /** 🆘 환자 폰의 빨간 낙상 화면 상태 (#275). 낙상 의심을 보낼 때 열고, 결과로 글을 바꾼다 */
    val fallAlarm: FallAlarm by lazy { FallAlarm() }

    /** 🆘 낙상 화면의 [상황 종료]·[직접 신고] (#275). 실제 119에는 연락하지 않는다 */
    /** 낙상 확인 중이라 거절된 "팔 접고 집으로"를 확인이 끝난 뒤 다시 보낸다 (#275) */
    val goHomeAfterCheck: GoHomeAfterCheck by lazy { GoHomeAfterCheck(send = ::sendGoHomeFoldArm) }

    private fun sendGoHomeFoldArm(): Boolean {
        val json = CarProtocol.command(RobotCommand.GoHomeFoldArm, CarButtons.SOURCE, null, System.currentTimeMillis())
        return CarConnectionService.forwardCommand(json) == ForwardResult.SENT
    }

    val fallAlarmActions: FallAlarmActions by lazy {
        FallAlarmActions(
            alarm = fallAlarm,
            handler = robotFallHandler,
            closeWatch = situationCloseWatch,
            sendGoHome = { sendGoHomeFoldArm().also { if (it) goHomeAfterCheck.start() } },
            closeAlert = { alertId, reason ->
                val me = authRepository.currentUser.value
                if (me == null) {
                    false
                } else {
                    val name = nameStore.get(me.uid) ?: me.displayName ?: "본인"
                    alertRepository.close(me.uid, alertId, me.uid, name, reason)
                    true
                }
            },
            log = CarHub::log,
        )
    }

    // ── 펫 채팅 · 보호자 질문 (#113) ──
    // 서버 저장·서버 함수·보호자 질문 저장소는 약속(인터페이스)으로 넣는다 (#216, 시험은 가짜)
    val chatCloud: ChatCloudStore by lazy { FirestoreChatCloud(FirebaseFirestore.getInstance()) }
    val cloudCaller: CloudCaller by lazy { FirebaseCloudCaller() }
    val guardianRelay: GuardianRelay by lazy {
        GuardianRelay(
            repo = FirestoreGuardianChats(FirebaseFirestore.getInstance()),
            composeReply = { patientName, petName ->
                val link = CarHub.link.value
                StatusReport.compose(
                    patientName = patientName,
                    petName = petName,
                    carConnected = link.state == LinkState.CONNECTED,
                    carStatus = link.message,
                    lastEvent = CarHub.events.value.firstOrNull(),
                )
            },
            addLog = ChatHub::addLog,
            scope = CoroutineScope(SupervisorJob() + Dispatchers.Main),
            warn = { Log.w("WatchOutChat", it) },
        )
    }
    val chatRoom: ChatRoom by lazy { ChatHub.create(appContext, chatCloud, cloudCaller) { guardianRelay } }

    // ── 계정 · 모드 세션 (#216) ──
    // 로그인한 계정과 모드를 보고 채팅·보호자 질문 받기·로봇카 정보를 켜고 끈다 (화면이 아니라 앱이 맡는다)
    val accountSession: AccountSession by lazy {
        AccountSession(
            users = authRepository.currentUser.map { it?.uid },
            roleOf = profileRepository::observeRole,
            patientOf = { uid -> linkRepository.observePatients(uid).map { it.firstOrNull()?.uid } },
            targets = AppSessionTargets(appContext, this),
            scope = CoroutineScope(SupervisorJob() + Dispatchers.Main),
        )
    }

    // ── 보호자 응급 영상 (#200) ──
    // 쓰러짐 확정 뒤 차가 영상을 올릴 수 있게 토큰을 받아 차에 넘긴다
    val carVideoAuth: CarVideoAuth by lazy {
        CarVideoAuth(
            currentUid = { authRepository.currentUser.value?.uid },
            fetchToken = ::fetchCarVideoToken,
            config = VideoFirebase::config,
            log = CarHub::log,
        )
    }

    // 환자 폰 "보호자가 보고 있어요"
    val liveWatch: LiveWatchObserver by lazy { LiveWatchObserver(VideoFirebase::database) }
}

/** 앱이 켜질 때 가장 먼저 만들어지는 객체. AndroidManifest의 android:name으로 연결한다. */
class WatchOutApp : Application() {
    val container: AppContainer by lazy { AppContainer(this) }

    override fun onCreate() {
        super.onCreate()
        ChatHub.install(container.chatRoom)
        // 로그인해 있던 계정의 펫 채팅 대화·로봇카 이름과 사진을 열고, 모드에 따라 보호자 질문 받기 등을 켠다 (#113, #216).
        // 로그인·로그아웃·모드 바꾸기도 이 세션이 계속 따라간다
        container.accountSession.start()
        VoiceRecorder.deleteLeftovers(this) // 지난번에 지우지 못한 녹음 임시 파일 (#216)
    }
}
