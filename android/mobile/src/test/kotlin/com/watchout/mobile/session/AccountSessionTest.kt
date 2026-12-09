// AccountSession 시험 (#216): 로그인·모드·연결한 가족이 바뀔 때 채팅·보호자 질문 받기·로봇카 정보를 켜고 끄는 순서.
package com.watchout.mobile.session

import com.watchout.mobile.profile.UserRole
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class AccountSessionTest {

    private val user = MutableStateFlow<String?>(null)
    private val roles = mutableMapOf<String, MutableStateFlow<UserRole?>>()
    private val patients = mutableMapOf<String, MutableStateFlow<String?>>()
    private val calls = mutableListOf<String>()

    private val targets = object : SessionTargets {
        override fun openAccount(uid: String) { calls += "open $uid" }
        override fun startPatient(uid: String) { calls += "patient $uid" }
        override fun startGuardian(uid: String, patientUid: String?) { calls += "guardian $uid → $patientUid" }
        override fun pause() { calls += "pause" }
        override fun signedOut() { calls += "signedOut" }
    }

    private fun roleOf(uid: String) = roles.getOrPut(uid) { MutableStateFlow(null) }
    private fun patientOf(uid: String) = patients.getOrPut(uid) { MutableStateFlow(null) }

    private fun TestScope.session() = AccountSession(
        users = user,
        roleOf = ::roleOf,
        patientOf = ::patientOf,
        targets = targets,
        scope = backgroundScope,
    ).also { it.start() }

    @Test
    fun `로그인하면 계정을 한 번 열고 모드에 따라 켠다`() = runTest(UnconfinedTestDispatcher()) {
        session()
        assertEquals(listOf("signedOut"), calls)
        calls.clear()

        roleOf("p1").value = UserRole.PATIENT
        user.value = "p1"

        assertEquals(listOf("open p1", "pause", "patient p1"), calls)
    }

    @Test
    fun `보호자 모드는 연결한 가족이 바뀔 때마다 다시 정하고, 같은 값이면 그대로 둔다`() = runTest(UnconfinedTestDispatcher()) {
        session()
        roleOf("g1").value = UserRole.GUARDIAN
        user.value = "g1"
        calls.clear()

        patientOf("g1").value = "p1"
        patientOf("g1").value = "p1"

        assertEquals(listOf("guardian g1 → p1"), calls)
    }

    @Test
    fun `모드를 바꾸면 그 모드로, 로그아웃하면 멈춘다`() = runTest(UnconfinedTestDispatcher()) {
        session()
        roleOf("u1").value = UserRole.PATIENT
        user.value = "u1"
        calls.clear()

        roleOf("u1").value = UserRole.GUARDIAN
        user.value = null

        assertEquals(listOf("guardian u1 → null", "signedOut"), calls)
    }

    @Test
    fun `다른 계정으로 로그인하면 새 계정을 연다`() = runTest(UnconfinedTestDispatcher()) {
        session()
        roleOf("a").value = UserRole.PATIENT
        roleOf("b").value = UserRole.PATIENT
        user.value = "a"
        calls.clear()

        user.value = "b"

        assertEquals(listOf("open b", "pause", "patient b"), calls)
    }

    @Test
    fun `모드를 읽다 실패하면 모름으로 보고 멈춰 둔다`() = runTest(UnconfinedTestDispatcher()) {
        val s = AccountSession(
            users = user,
            roleOf = { flow { throw IllegalStateException("offline") } },
            patientOf = ::patientOf,
            targets = targets,
            scope = backgroundScope,
        )
        s.start()
        calls.clear()

        user.value = "u1"

        assertEquals(listOf("open u1", "pause"), calls)
        assertEquals(SessionMode.NoRole("u1"), s.mode)
    }

    @Test
    fun `이름이 바뀌면 지금 모드를 다시 적용한다`() = runTest(UnconfinedTestDispatcher()) {
        val s = session()
        roleOf("g1").value = UserRole.GUARDIAN
        patientOf("g1").value = "p1"
        user.value = "g1"
        calls.clear()

        s.refresh()

        assertEquals(listOf("guardian g1 → p1"), calls)
    }
}
