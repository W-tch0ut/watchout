// 앱 시작점(Application)과 앱 전체가 함께 쓰는 부품 보관함([AppContainer]).
// 저장소·로봇카·워치·문자·푸시·백업 부품을 한 번만 만들어 모든 화면이 나눠 쓴다 (#42, #77, #78, #110, #113).

package com.watchout.mobile

import android.app.Application
import android.content.Context
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.messaging.FirebaseMessaging
import com.watchout.mobile.alert.AlertRepository
import com.watchout.mobile.alert.FirestoreAlertRepository
import com.watchout.mobile.auth.AuthRepository
import com.watchout.mobile.auth.FirebaseAuthRepository
import com.watchout.mobile.auth.GoogleSignInHelper
import com.watchout.mobile.backup.BackupManager
import com.watchout.mobile.backup.WatchGestureTransfer
import com.watchout.mobile.car.CarFinder
import com.watchout.mobile.car.CarSession
import com.watchout.mobile.car.DataLayerWatchRepository
import com.watchout.mobile.car.ServiceCarSession
import com.watchout.mobile.car.WatchRepository
import com.watchout.mobile.car.WifiCarFinder
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.emergency.RobotFallHandler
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
import com.watchout.mobile.sms.AndroidSmsSender
import com.watchout.mobile.sms.PrefsSmsSettingsStore
import com.watchout.mobile.sms.SmsSender
import com.watchout.mobile.sms.SmsSettingsStore
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.tasks.await

/**
 * 앱 전체에서 함께 쓰는 부품 보관함.
 * 저장소를 한 번만 만들어 모든 화면이 같은 것을 쓰게 한다.
 * (by lazy: 처음 쓸 때 만든다)
 */
class AppContainer(context: Context) {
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
    val googleSignIn: GoogleSignInHelper by lazy { GoogleSignInHelper(context.applicationContext) }

    // ── 로봇카 · 워치 ──
    // 로봇카 찾기(Wi-Fi)·워치 연결(Data Layer) (#42 데모)
    val carFinder: CarFinder by lazy { WifiCarFinder(context.applicationContext) }
    val watchRepository: WatchRepository by lazy { DataLayerWatchRepository(context.applicationContext) }
    val carSession: CarSession by lazy { ServiceCarSession(context.applicationContext) }

    // ── 응급 문자 ──
    val smsSender: SmsSender by lazy { AndroidSmsSender(context) }
    val smsSettingsStore: SmsSettingsStore by lazy { PrefsSmsSettingsStore(context.applicationContext) }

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
}

/** 앱이 켜질 때 가장 먼저 만들어지는 객체. AndroidManifest의 android:name으로 연결한다. */
class WatchOutApp : Application() {
    val container: AppContainer by lazy { AppContainer(this) }

    override fun onCreate() {
        super.onCreate()
        // 로그인해 있던 계정의 펫 채팅 대화와 로봇카 이름·사진을 읽는다 (#113). 앱을 껐다 켜도 남게
        val uid = container.authRepository.currentUser.value?.uid
        ChatHub.useAccount(this, uid)
        PetProfile.useAccount(this, uid)
        DevMode.load(this) // 개발자 모드 켜짐 여부 (#139)
    }
}
