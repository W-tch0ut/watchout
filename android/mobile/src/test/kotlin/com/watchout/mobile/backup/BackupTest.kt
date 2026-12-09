// 백업 테스트 (#110): 암호화·JSON 변환, 내보내기·불러오기(중복 번호·최대 인원), 계정 초기화.

package com.watchout.mobile.backup

import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.guardian.GuardianRepository
import com.watchout.mobile.sms.SmsSettings
import com.watchout.mobile.sms.SmsSettingsStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.runTest
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class BackupTest {

    // ---------- 가짜 저장소 (가짜 전화번호만 쓴다) ----------

    private class MemoryGuardians(initial: List<Guardian> = emptyList()) : GuardianRepository {
        val list = MutableStateFlow(initial)
        private var nextId = 100

        override fun observe(uid: String): Flow<List<Guardian>> = list

        override suspend fun save(uid: String, guardian: Guardian) {
            list.value = list.value + guardian.copy(id = "g${nextId++}")
        }

        override suspend fun delete(uid: String, guardianId: String) {
            list.value = list.value.filterNot { it.id == guardianId }
        }
    }

    private class MemorySms(var value: SmsSettings = SmsSettings()) : SmsSettingsStore {
        override fun load() = value

        override fun save(settings: SmsSettings) {
            value = settings
        }
    }

    private class FakeWatch(var onWatch: String? = null, val connected: Boolean = true) : GestureTransfer {
        override suspend fun exportFromWatch() = if (connected) onWatch else null

        override suspend fun importToWatch(json: String): Boolean {
            if (connected) onWatch = json
            return connected
        }
    }

    private val mom = Guardian("g1", "엄마", "어머니", "01011112222")
    private val sms = SmsSettings("홍길동", "서울시 어딘가 1", "혈압약")
    private val gesturesJson = """[{"id":"g1","name":"부르기"}]"""
    private val pw = "1234".toCharArray()

    // ---------- 암호화 ----------

    @Test
    fun `잠근 백업은 같은 비밀번호로만 열린다`() {
        val locked = BackupCrypto.encrypt("비밀 내용 010", pw)

        assertFalse("010" in locked, "내용이 그대로 보이면 안 된다")
        assertEquals("비밀 내용 010", BackupCrypto.decrypt(locked, pw))
        val e = assertThrows(BackupCrypto.BadBackupException::class.java) {
            BackupCrypto.decrypt(locked, "9999".toCharArray())
        }
        assertEquals(BackupCrypto.Reason.WRONG_PASSWORD, e.reason)
    }

    @Test
    fun `같은 내용도 잠글 때마다 결과가 다르다 (소금·IV를 새로 뽑음)`() {
        assertTrue(BackupCrypto.encrypt("a", pw) != BackupCrypto.encrypt("a", pw))
    }

    @Test
    fun `백업이 아닌 파일과 손상된 파일을 알아챈다`() {
        val notBackup = assertThrows(BackupCrypto.BadBackupException::class.java) { BackupCrypto.decrypt("hello", pw) }
        assertEquals(BackupCrypto.Reason.NOT_BACKUP, notBackup.reason)

        val locked = BackupCrypto.encrypt("내용", pw)
        val data = Regex("\"data\":\"([^\"]+)\"").find(locked)!!.groupValues[1]
        // 첫 글자를 다른 글자로 바꾼다 (원래 "A"면 "B"로: 늘 "A"로 바꾸면 64번에 1번 아무것도 안 바뀌어 시험이 실패했다)
        val first = if (data[0] == 'A') "B" else "A"
        val broken = locked.replace(data, first + data.drop(1))
        val e = assertThrows(BackupCrypto.BadBackupException::class.java) { BackupCrypto.decrypt(broken, pw) }
        assertEquals(BackupCrypto.Reason.WRONG_PASSWORD, e.reason)
    }

    @Test
    fun `너무 짧은 비밀번호는 거절한다`() {
        assertThrows(IllegalArgumentException::class.java) { BackupCrypto.encrypt("a", "12".toCharArray()) }
    }

    // ---------- 내보내기 · 불러오기 ----------

    @Test
    fun `응급 문자·보호자·워치 제스처를 담아 내보내고 그대로 다시 연다`() = runTest {
        val manager = BackupManager(MemoryGuardians(listOf(mom)), MemorySms(sms), FakeWatch(gesturesJson), now = { 42L })

        val data = manager.open(manager.export("me", pw), pw)

        assertEquals(42L, data.createdAtMs)
        assertEquals(sms, data.sms)
        assertEquals(listOf(mom.copy(id = null)), data.guardians)
        assertEquals(gesturesJson, data.gesturesJson)
    }

    @Test
    fun `워치가 연결돼 있지 않으면 제스처 없이 내보낸다`() = runTest {
        val manager = BackupManager(MemoryGuardians(), MemorySms(sms), FakeWatch(gesturesJson, connected = false))

        assertNull(manager.open(manager.export("me", pw), pw).gesturesJson)
    }

    @Test
    fun `새 폰에서 불러오면 문자·보호자·제스처가 돌아온다`() = runTest {
        val backup = BackupData(1L, sms, listOf(mom.copy(id = null)), gesturesJson)
        val guardians = MemoryGuardians()
        val newSms = MemorySms()
        val watch = FakeWatch()

        val r = BackupManager(guardians, newSms, watch).restore("me", backup)

        assertEquals(RestoreResult(smsRestored = true, guardiansAdded = 1, guardiansSkipped = 0, gesturesRestored = true), r)
        assertEquals(sms, newSms.value)
        assertEquals(listOf("01011112222"), guardians.list.value.map { it.phone })
        assertEquals(gesturesJson, watch.onWatch)
    }

    @Test
    fun `이미 있는 번호는 다시 넣지 않고, 최대 5명을 넘기지 않는다`() = runTest {
        val existing = (1..4).map { Guardian("x$it", "가족$it", "가족", "0101234000$it") }
        val guardians = MemoryGuardians(existing)
        val backup = BackupData(
            1L,
            SmsSettings(),
            listOf(
                existing[0].copy(id = null), // 이미 있음
                Guardian(null, "새1", "친구", "01099990001"),
                Guardian(null, "새2", "친구", "01099990002"), // 5명이 넘음
                Guardian(null, "잘못", "친구", "123"), // 번호 형식 틀림
            ),
            null,
        )

        val r = BackupManager(guardians, MemorySms(sms), FakeWatch()).restore("me", backup)

        assertEquals(1, r.guardiansAdded)
        assertEquals(3, r.guardiansSkipped)
        assertEquals(5, guardians.list.value.size)
        assertFalse(r.smsRestored, "백업 문자 내용이 비어 있으면 지금 내용을 지우지 않는다")
        assertNull(r.gesturesRestored)
    }

    // ---------- 초기화 ----------

    @Test
    fun `계정 초기화는 보호자·문자·워치 제스처를 지운다`() = runTest {
        val guardians = MemoryGuardians(listOf(mom, mom.copy(id = "g2", phone = "01033334444")))
        val smsStore = MemorySms(sms)
        val watch = FakeWatch(gesturesJson)

        val r = BackupManager(guardians, smsStore, watch).reset("me")

        assertEquals(ResetResult(guardiansDeleted = 2, gesturesCleared = true), r)
        assertTrue(guardians.list.value.isEmpty())
        assertEquals(SmsSettings(), smsStore.value)
        assertEquals(BackupManager.EMPTY_GESTURES, watch.onWatch)
    }
}
