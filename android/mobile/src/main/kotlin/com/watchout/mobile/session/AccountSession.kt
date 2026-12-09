// 앱 수준 계정·모드 세션 (#216): 로그인한 계정과 모드(본인·보호자)를 보고 채팅·보호자 질문 받기·로봇카 정보를 켜고 끈다.
// 전에는 화면(LaunchedEffect)이 정해서 화면이 없으면(푸시로 깨어남 등) 어긋났다. 판단은 PC에서 시험한다.
package com.watchout.mobile.session

import com.watchout.mobile.profile.UserRole
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onStart
import kotlinx.coroutines.launch

/** 지금 계정·모드 */
sealed interface SessionMode {
    /** 로그아웃 */
    data object SignedOut : SessionMode

    /** 로그인했지만 모드를 아직 모른다 (고르는 중·읽는 중) */
    data class NoRole(val uid: String) : SessionMode

    /** 본인(환자) 모드 */
    data class Patient(val uid: String) : SessionMode

    /** 보호자 모드. 연결한 가족이 없으면 [patientUid]가 null */
    data class Guardian(val uid: String, val patientUid: String?) : SessionMode
}

/**
 * 세션이 켜고 끄는 것 (#216). 실제는 [AppSessionTargets](ChatHub·GuardianRelay·PetProfile), 시험은 가짜.
 */
interface SessionTargets {
    /** 이 계정의 채팅 기록·로봇카 이름과 사진을 연다 (계정이 바뀔 때 한 번) */
    fun openAccount(uid: String)

    /** 본인 모드: 채팅은 이 폰이 직접, 보호자 질문에 답하기, 로봇카 정보를 서버와 맞추기 */
    fun startPatient(uid: String)

    /** 보호자 모드: 채팅은 [patientUid]의 폰에 묻고, 로봇카 이름·사진은 그 가족 것을 따라 본다. 보호자 질문에는 답하지 않는다 */
    fun startGuardian(uid: String, patientUid: String?)

    /** 모드를 모를 때: 보호자 질문 받기·보호자 모드 묻기를 멈춘다 */
    fun pause()

    /**
     * 로그아웃: 위 것을 모두 멈추고 앞 사람의 로봇카 이름·사진을 지운다.
     * **로봇카 연결 서비스는 끄지 않는다**: 로봇카 연결은 계정이 아니라 이 폰에 딸린 것이고,
     * 로그인하지 않아도 워치 낙상을 로봇카로 넘겨 확인하게 한다 (보호자 알림은 "로그인이 필요해요"로 알린다).
     */
    fun signedOut()
}

/**
 * 앱에 하나인 계정·모드 세션 (#216). 로그인([users])과 모드([roleOf]), 보호자면 연결한 가족([patientOf])을 보고
 * [SessionTargets]를 켜고 끈다. 앱이 켜질 때 [start]한다 (WatchOutApp). 화면이 없어도(푸시로 깨어남) 같은 상태가 된다.
 *
 * 같은 모드가 다시 오면 아무것도 하지 않는다. 모드·가족을 읽다 실패하면 모름([SessionMode.NoRole])·가족 없음으로 본다.
 * 이름이 바뀌면 [refresh]로 지금 모드를 다시 적용한다 (보호자 모드에서 묻는 사람 이름).
 */
@OptIn(ExperimentalCoroutinesApi::class)
class AccountSession(
    private val users: Flow<String?>,
    private val roleOf: (uid: String) -> Flow<UserRole?>,
    private val patientOf: (guardianUid: String) -> Flow<String?>,
    private val targets: SessionTargets,
    private val scope: CoroutineScope,
) {
    /** 지금 적용된 모드 (시험·화면 확인용) */
    @Volatile
    var mode: SessionMode? = null
        private set

    private var openedUid: String? = null

    /** 세션을 시작한다 (한 번) */
    fun start(): Job = scope.launch {
        users.distinctUntilChanged()
            .flatMapLatest { uid -> if (uid == null) flowOf(SessionMode.SignedOut) else modesOf(uid) }
            .distinctUntilChanged()
            .collect(::apply)
    }

    /** 이름 등이 바뀌었다: 지금 모드를 다시 적용한다 */
    fun refresh() {
        scope.launch { mode?.let { apply(it, force = true) } }
    }

    private fun modesOf(uid: String): Flow<SessionMode> =
        roleOf(uid)
            .catch { emit(null) }
            .distinctUntilChanged()
            .flatMapLatest { role ->
                when (role) {
                    UserRole.PATIENT -> flowOf(SessionMode.Patient(uid))
                    UserRole.GUARDIAN -> patientOf(uid)
                        .catch { emit(null) }
                        .map<String?, SessionMode> { SessionMode.Guardian(uid, it) }
                    null -> flowOf(SessionMode.NoRole(uid))
                }
            }
            .onStart { emit(SessionMode.NoRole(uid)) }

    private fun apply(next: SessionMode, force: Boolean = false) {
        if (!force && next == mode) return
        mode = next
        val uid = when (next) {
            SessionMode.SignedOut -> null
            is SessionMode.NoRole -> next.uid
            is SessionMode.Patient -> next.uid
            is SessionMode.Guardian -> next.uid
        }
        if (uid != null && uid != openedUid) targets.openAccount(uid)
        openedUid = uid
        when (next) {
            SessionMode.SignedOut -> targets.signedOut()
            is SessionMode.NoRole -> targets.pause()
            is SessionMode.Patient -> targets.startPatient(next.uid)
            is SessionMode.Guardian -> targets.startGuardian(next.uid, next.patientUid)
        }
    }
}
