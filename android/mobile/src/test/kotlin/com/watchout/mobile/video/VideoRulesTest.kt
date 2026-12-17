// 보호자 응급 영상의 순수 규칙 시험 (#200): 버튼 보이기, "보고 있어요" 띠, 남은 시간·안내 글, DB 주소, 파일 이름.
package com.watchout.mobile.video

import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.alert.EmergencyAlert
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test
import java.time.ZoneId
import java.util.Base64

class VideoRulesTest {
    private val hour = 60 * 60 * 1000L
    private val now = 1_796_000_000_000L

    private fun alert(source: AlertSource = AlertSource.ROBOT, createdAt: Long? = now) =
        EmergencyAlert("a1", "p1", createdAt, moving = false, source = source, photo = null, ackedByName = null)

    // ── 버튼 ──

    @Test
    fun `로봇카 알림은 24시간 안이면 두 버튼, 7일 안이면 다운로드만`() {
        assertEquals(VideoButtons.Shown(live = true, download = true), VideoButtons.visible(alert(), now))
        assertEquals(VideoButtons.Shown(true, true), VideoButtons.visible(alert(createdAt = now - 24 * hour + 1), now))
        assertEquals(VideoButtons.Shown(false, true), VideoButtons.visible(alert(createdAt = now - 24 * hour), now))
        assertEquals(VideoButtons.Shown(false, true), VideoButtons.visible(alert(createdAt = now - 7 * 24 * hour + 1), now))
        assertEquals(VideoButtons.Shown(false, false), VideoButtons.visible(alert(createdAt = now - 7 * 24 * hour), now))
    }

    @Test
    fun `방금 만들어 시각을 모르는 알림은 방금으로 본다`() {
        assertEquals(VideoButtons.Shown(true, true), VideoButtons.visible(alert(createdAt = null), now))
    }

    @Test
    fun `테스트 알림도 영상 버튼이 있다 (시연용)`() {
        assertEquals(VideoButtons.Shown(true, true), VideoButtons.visible(alert(source = AlertSource.TEST), now))
    }

    @Test
    fun `확인 못 한 낙상 의심은 영상 버튼이 없다`() {
        assertEquals(VideoButtons.Shown(false, false), VideoButtons.visible(alert(source = AlertSource.UNCHECKED), now))
    }

    // ── 환자 폰 "보고 있어요" ──

    @Test
    fun `보호자가 보는 동안만 띠를 띄운다`() {
        val r = LiveWatch.parse(mapOf("until" to now + 1000, "by" to "김딸"))!!
        assertEquals(LiveRequest(now + 1000, "김딸"), r)
        assertEquals("👀 김딸님이 로봇카 카메라로 보고 있어요", LiveWatch.banner(r, now))
        assertNull(LiveWatch.banner(r, now + 1000)) // 끝 시각이 되면 숨긴다
        assertNull(LiveWatch.banner(null, now))
        assertEquals("👀 보호자님이 로봇카 카메라로 보고 있어요", LiveWatch.banner(LiveRequest(now + 1, ""), now))
    }

    @Test
    fun `요청 칸 형식이 틀리면 없는 것으로 본다`() {
        assertNull(LiveWatch.parse(null))
        assertNull(LiveWatch.parse("text"))
        assertNull(LiveWatch.parse(mapOf("by" to "김딸")))
        assertEquals(LiveRequest(5, ""), LiveWatch.parse(mapOf("until" to 5.0)))
    }

    // ── 실시간 영상 화면 ──

    @Test
    fun `남은 시간은 분·초로, 지나면 0초`() {
        assertEquals("3:00", LiveViewRules.remaining(now + 180_000, now))
        assertEquals("2:05", LiveViewRules.remaining(now + 124_100, now))
        assertEquals("0:00", LiveViewRules.remaining(now - 5, now))
    }

    @Test
    fun `첫 장을 기다리다 늦으면, 받은 뒤 5초 끊기면 오지 않아요`() {
        assertEquals(LiveViewRules.WAITING, LiveViewRules.notice(startedAt = 0, lastFrameAt = null, now = 1_000))
        assertEquals(LiveViewRules.NOT_COMING, LiveViewRules.notice(0, null, LiveViewRules.FIRST_FRAME_WAIT_MS))
        assertNull(LiveViewRules.notice(0, lastFrameAt = 10_000, now = 14_999))
        assertEquals(LiveViewRules.NOT_COMING, LiveViewRules.notice(0, 10_000, 15_000))
        assertNull(LiveViewRules.notice(startedAt = null, lastFrameAt = null, now = 99_999)) // 아직 시작 전
    }

    @Test
    fun `서버 거절 까닭을 읽을 수 있는 글로`() {
        assertEquals("볼 수 없는 알림이에요", LiveViewRules.errorMessage("PERMISSION_DENIED"))
        assertEquals("실시간 영상은 쓰러짐 확인 뒤 24시간까지만 볼 수 있어요", LiveViewRules.errorMessage("FAILED_PRECONDITION"))
        assertEquals(LiveViewRules.errorMessage(null), LiveViewRules.errorMessage("INTERNAL"))
    }

    @Test
    fun `프레임 칸의 Base64 JPEG을 읽는다`() {
        val b64 = Base64.getEncoder().encodeToString(byteArrayOf(1, 2, 3))
        assertEquals(LiveFrame(byteArrayOf(1, 2, 3), 7), LiveFrame.parse(mapOf("jpg" to b64, "ts" to 7L)))
        assertNull(LiveFrame.parse(mapOf("jpg" to "!!!")))
        assertNull(LiveFrame.parse(mapOf("jpg" to "")))
        assertNull(LiveFrame.parse(null))
    }

    // ── Firebase 값 ──

    @Test
    fun `DB 주소는 설정 값, 없으면 프로젝트 기본 주소`() {
        assertEquals("https://x.example", VideoFirebase.dbUrl("https://x.example", "proj"))
        assertEquals("https://proj-default-rtdb.asia-southeast1.firebasedatabase.app", VideoFirebase.dbUrl(null, "proj"))
        assertEquals("https://proj-default-rtdb.asia-southeast1.firebasedatabase.app", VideoFirebase.dbUrl("", "proj"))
        assertNull(VideoFirebase.dbUrl(null, null))
        assertEquals("live/p1/request", VideoFirebase.requestPath("p1"))
        assertEquals("live/p1/frame", VideoFirebase.framePath("p1"))
    }

    @Test
    fun `출동 영상 위치와 받을 파일 이름`() {
        assertEquals("dispatch/p1/a1.mp4", DispatchVideo.storagePath("p1", "a1"))
        val seoul = ZoneId.of("Asia/Seoul")
        // 2026-12-09 14:03 (서울)
        val t = java.time.ZonedDateTime.of(2026, 12, 9, 14, 3, 30, 0, seoul).toInstant().toEpochMilli()
        assertEquals("WatchOut_출동영상_20261209_1403.mp4", DispatchVideo.fileName(t, now, seoul))
        assertEquals(DispatchVideo.fileName(t, 0, seoul), DispatchVideo.fileName(null, t, seoul)) // 시각을 모르면 지금
    }
}
