// 로봇카 활동 기록 쓰기 시험 (#302): 로그인·한 줄로 다듬기·1분 상한·실패해도 조용히.
package com.watchout.mobile.activity

import com.watchout.mobile.fakes.FakeActivityRepository
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.ZoneId

class ActivityRecorderTest {
    private val repo = FakeActivityRepository()
    private val scope = TestScope(StandardTestDispatcher())
    private var uid: String? = "patient"
    private var now = 0L
    private val recorder = ActivityRecorder(repo, { uid }, scope) { now }

    @Test
    fun `로그인한 환자 아래에 한 줄로 남긴다`() {
        assertTrue(recorder.record(ActivityOrigin.WATCH, "⌚ 워치  손짓\n'부르기' → 이리 와", ok = true))
        scope.advanceUntilIdle()

        assertEquals(listOf("patient" to NewActivity("⌚ 워치 손짓 '부르기' → 이리 와", ActivityOrigin.WATCH, true)), repo.added)
    }

    @Test
    fun `로그인하지 않았으면 남기지 않는다`() {
        uid = null
        assertFalse(recorder.record(ActivityOrigin.PHONE, "📱 이리 와", ok = true))
        scope.advanceUntilIdle()
        assertTrue(repo.added.isEmpty())
    }

    @Test
    fun `1분에 20개까지만 남기고 1분이 지나면 다시 남긴다`() {
        repeat(ActivityRecorder.MAX_PER_MINUTE) { assertTrue(recorder.record(ActivityOrigin.WATCH, "x$it", ok = false)) }
        assertFalse(recorder.record(ActivityOrigin.WATCH, "넘침", ok = false))
        now = 60_000
        assertTrue(recorder.record(ActivityOrigin.WATCH, "다시", ok = false))
        scope.advanceUntilIdle()
        assertEquals(ActivityRecorder.MAX_PER_MINUTE + 1, repo.added.size)
    }

    @Test
    fun `저장이 실패해도 예외를 내지 않는다`() {
        repo.failAdd = true
        assertTrue(recorder.record(ActivityOrigin.CHAT, "💬 채팅 → 멈춰", ok = true))
        scope.advanceUntilIdle()
        assertTrue(repo.added.isEmpty())
    }

    @Test
    fun `글은 한 줄로 120자까지`() {
        assertEquals("a b c", ActivityText.clean("  a\n b\t c "))
        val long = ActivityText.clean("가".repeat(200))
        assertEquals(ActivityText.MAX_TEXT, long.length)
        assertTrue(long.endsWith("…"))
    }

    @Test
    fun `오늘은 시각만 다른 날은 날짜도 쓰고 못 보낸 것은 표시`() {
        val zone = ZoneId.of("Asia/Seoul")
        val day = 1_797_300_000_000L // 2026-12-15 경 (한국)
        val a = CarActivity("1", "📱 이리 와 (로봇카 연결 안 됨)", ActivityOrigin.PHONE, ok = false, createdAtMillis = day)
        val sameDay = ActivityFormat.line(a, day + 60_000, zone)
        assertTrue(sameDay.matches(Regex("\\d\\d:\\d\\d  ⛔ 📱 이리 와 \\(로봇카 연결 안 됨\\)")), sameDay)
        val later = ActivityFormat.time(day, day + 3 * 86_400_000L, zone)
        assertTrue(later.matches(Regex("\\d{1,2}/\\d{1,2} \\d\\d:\\d\\d")), later)
        assertEquals("방금", ActivityFormat.time(null, day, zone))
        assertFalse(ActivityFormat.line(a.copy(ok = true), day, zone).contains("⛔"))
    }

    @Test
    fun `모르는 출처는 폰으로 본다`() {
        assertEquals(ActivityOrigin.WATCH, ActivityOrigin.fromFirestore("watch"))
        assertEquals(ActivityOrigin.PHONE, ActivityOrigin.fromFirestore("새것"))
        assertEquals(ActivityOrigin.PHONE, ActivityOrigin.fromFirestore(null))
    }
}
