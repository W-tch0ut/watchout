// 사용자 프로필 저장소의 약속(인터페이스): 역할, 앱 이름, 로봇카 이름·사진 (#113).

package com.watchout.mobile.profile

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOf

/**
 * 사용자 정보(역할·앱 이름·로봇카 이름과 사진) 저장소.
 * 화면·ViewModel은 이 약속만 알고, 실제 저장 방법(Firestore)은 [FirestoreProfileRepository]가 맡는다.
 * 테스트에서는 가짜 저장소로 바꿔 끼운다.
 */
interface ProfileRepository {
    // ── 역할 ──

    /** [uid]의 역할을 실시간으로 흘려보낸다. 아직 안 골랐으면 null */
    fun observeRole(uid: String): Flow<UserRole?>

    /** [uid]의 역할을 저장한다. 실패하면 예외를 던진다. */
    suspend fun setRole(uid: String, role: UserRole)

    // ── 앱 이름 (#113) ──
    // 아래 함수들은 기본 구현이 있어서, 역할만 다루는 가짜 저장소(테스트)는 따로 만들지 않아도 된다

    /**
     * [uid]가 앱에서 정한 이름 (#113). 본인과 **연결된 상대**(보호자 ↔ 환자)가 읽을 수 있다.
     * 정하지 않았거나 읽을 수 없으면 null.
     */
    fun observeName(uid: String): Flow<String?> = flowOf(null)

    /** 내 이름을 저장한다. 실패하면 예외 */
    suspend fun setName(uid: String, name: String) = Unit

    // ── 로봇카 이름·사진 (#113) ──

    /** 로봇카 이름·사진 (#113). 환자가 정하고, 연결된 보호자도 읽는다. (이름, JPEG). 없으면 null */
    fun observePet(uid: String): Flow<Pair<String?, ByteArray?>> = flowOf(null to null)

    /** 로봇카 이름·사진 저장. null은 그대로 두기, 빈 사진은 기본 그림으로 */
    suspend fun setPet(uid: String, name: String?, photo: ByteArray?) = Unit
}
