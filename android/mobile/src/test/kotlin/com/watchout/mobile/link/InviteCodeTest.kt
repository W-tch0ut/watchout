// InviteCode 시험: 6자리 코드 정리 (#50), 서버가 거절한 까닭 → 안내 (#217).
// 코드 뽑기·만료·예전 코드 지우기는 서버(firebase/functions/invite.js)로 옮겨 invite.test.js에서 시험한다.
package com.watchout.mobile.link

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class InviteCodeTest {

    @Test
    fun `입력할 때 띄어쓰기나 하이픈을 넣어도 숫자 6자리로 정리한다`() {
        assertEquals("123456", InviteCode.normalize("123 456"))
        assertEquals("123456", InviteCode.normalize("123-456"))
        assertEquals("000001", InviteCode.normalize("000001"))
    }

    @Test
    fun `6자리가 아니면 null`() {
        assertNull(InviteCode.normalize(""))
        assertNull(InviteCode.normalize("12345"))
        assertNull(InviteCode.normalize("1234567"))
        assertNull(InviteCode.normalize("abcdef"))
    }

    @Test
    fun `서버가 알려 준 까닭을 안내로 바꾼다 (#217)`() {
        assertEquals(LinkError.NOT_FOUND, LinkError.fromServer("not_found", LinkError.LINK_FAILED))
        assertEquals(LinkError.EXPIRED, LinkError.fromServer("expired", LinkError.LINK_FAILED))
        assertEquals(LinkError.SELF, LinkError.fromServer("self", LinkError.LINK_FAILED))
        assertEquals(LinkError.TOO_MANY_TRIES, LinkError.fromServer("too_many", LinkError.LINK_FAILED))
        assertEquals(LinkError.DAILY_LIMIT, LinkError.fromServer("daily_limit", LinkError.INVITE_FAILED))
    }

    @Test
    fun `서버 답 읽기 - 코드는 6자리만, 환자는 uid가 있어야 (#217)`() {
        assertEquals("012345", FirestoreLinkRepository.codeFrom(mapOf("code" to "012345")))
        assertNull(FirestoreLinkRepository.codeFrom(mapOf("code" to "12")))
        assertNull(FirestoreLinkRepository.codeFrom(mapOf("code" to 123456)))
        assertNull(FirestoreLinkRepository.codeFrom(null))

        assertEquals(
            LinkedPatient("p1", "홍길동"),
            FirestoreLinkRepository.patientFrom(mapOf("patientUid" to "p1", "patientName" to "홍길동")),
        )
        assertEquals(LinkedPatient("p1", ""), FirestoreLinkRepository.patientFrom(mapOf("patientUid" to "p1")))
        assertNull(FirestoreLinkRepository.patientFrom(mapOf("patientUid" to "")))
        assertNull(FirestoreLinkRepository.patientFrom(emptyMap<String, Any>()))
    }

    @Test
    fun `까닭을 모르면(인터넷 끊김 등) 정해 둔 안내`() {
        assertEquals(LinkError.LINK_FAILED, LinkError.fromServer(null, LinkError.LINK_FAILED))
        assertEquals(LinkError.INVITE_FAILED, LinkError.fromServer("nope", LinkError.INVITE_FAILED))
    }
}
