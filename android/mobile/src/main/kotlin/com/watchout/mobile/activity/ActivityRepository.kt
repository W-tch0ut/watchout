// 로봇카 활동 기록 저장소 약속 (#302). 실제는 FirestoreActivityRepository, 시험은 가짜.
package com.watchout.mobile.activity

import kotlinx.coroutines.flow.Flow

/**
 * Firestore `users/{환자 uid}/activity`.
 * - 쓰기: 환자 본인 폰만 (로봇카에 명령을 보내는 폰)
 * - 읽기: 환자 본인 + 연결된 보호자
 */
interface ActivityRepository {
    /** 최근 기록 [limit]개, 새 것부터 */
    fun observe(patientUid: String, limit: Long = DEFAULT_LIMIT): Flow<List<CarActivity>>

    suspend fun add(patientUid: String, activity: NewActivity)

    companion object {
        const val DEFAULT_LIMIT = 30L
    }
}
