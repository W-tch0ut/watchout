// 응급 알림 한 건과 그 주변 값들 (#50).
// AlertSource(누가 만들었나), AlertPhoto(작은 JPEG), EmergencyAlert·NewAlert, AlertError, AlertFormat(화면 글자).
package com.watchout.mobile.alert

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** 알림을 누가 만들었나 */
enum class AlertSource(val firestoreValue: String) {
    /** 환자 모드의 [테스트 응급 알림] 버튼 (로봇카 없이 데모) */
    TEST("test"),

    /** 로봇카가 워치 충격 + 카메라 확인으로 쓰러짐을 확정 ([com.watchout.mobile.emergency.RobotFallHandler], #78) */
    ROBOT("robot"),

    /**
     * 낙상 의심인데 로봇카가 꺼져 있거나 연결이 끊겨 카메라로 확인하지 못했다 (#224).
     * 쓰러짐 "확인"이 아니라 "의심"으로 보여 주고, 사진·움직임은 없다.
     */
    UNCHECKED("unchecked"),
    ;

    companion object {
        /**
         * 없으면(아주 옛 알림) 로봇카 확정으로 보고, 모르는 값이면 "확인 못 한 의심"으로 본다 (#257):
         * 모르는 알림을 "쓰러짐 확인"으로 보여 주고 영상 버튼까지 띄우는 것보다 덜 위험하다.
         */
        fun fromFirestore(value: String?): AlertSource =
            if (value == null) ROBOT else entries.firstOrNull { it.firestoreValue == value } ?: UNCHECKED
    }
}

/**
 * 보호자가 알림을 어떻게 마무리했나 (#275). 둘 다 로봇카는 팔을 접고 집으로 간다.
 * @property firestoreValue Firestore `closedReason` 값
 */
enum class CloseReason(val firestoreValue: String) {
    /** ✅ 상황 종료: 괜찮아졌다 */
    ENDED("ended"),

    /** 🚑 직접 신고: 보호자가 119에 신고했다고 남긴다. **실제 119에는 연락하지 않는다** (시뮬레이션, CLAUDE.md) */
    REPORTED("reported"),
    ;

    companion object {
        /** 모르는 값이면 상황 종료로 본다 (닫힌 것은 확실하다) */
        fun fromFirestore(value: String?): CloseReason? =
            if (value == null) null else entries.firstOrNull { it.firestoreValue == value } ?: ENDED
    }
}

/**
 * 응급 사진 (작게 줄인 JPEG).
 * ByteArray는 ==로 내용을 비교하지 않아서, 내용으로 비교하도록 감싼다.
 */
class AlertPhoto(val jpeg: ByteArray) {
    override fun equals(other: Any?): Boolean = other is AlertPhoto && jpeg.contentEquals(other.jpeg)

    override fun hashCode(): Int = jpeg.contentHashCode()

    companion object {
        /** Firestore 문서 하나는 1MB까지라서 사진은 500KB까지만 넣는다 (보안 규칙도 같은 값) */
        const val MAX_BYTES = 500 * 1024
    }
}

/**
 * 응급 알림 한 건 (#50). 쓰러짐이 **확정**된 경우에 만든다.
 * 예외: 로봇카가 확인하러 못 간 낙상 의심([AlertSource.UNCHECKED], #224)
 *
 * Firestore 위치: users/{환자 uid}/alerts/{id}
 * 필드: kind("fall"), source("test"/"robot"/"unchecked"), moving, call119("simulated"), photo(선택), createdAt,
 *       ackedBy·ackedByName·ackedAt (보호자가 [확인했어요]를 누르면),
 *       closedBy·closedByName·closedAt·closedReason (보호자가 [상황 종료]·[직접 신고]를 누르면, 한 번만, #275)
 *
 * 영상·센서 원본은 넣지 않는다. 응급 확정 때 찍은 사진 한 장과 "움직임 있음/없음"만 담는다.
 *
 * @property createdAtMillis 서버 시각. 방금 만들어 아직 서버 시각을 모르면 추정값.
 * @property ackedByName 처음 확인한 보호자 이름. 아직 아무도 확인 안 했으면 null.
 * @property closedByName 상황을 마무리한 보호자 이름. 아직이면 null (#275)
 * @property closedReason 어떻게 마무리했나. 아직이면 null
 * @property closedAtMillis 마무리한 서버 시각. 방금 눌러 아직 모르면 추정값
 */
data class EmergencyAlert(
    val id: String,
    val patientUid: String,
    val createdAtMillis: Long?,
    val moving: Boolean,
    val source: AlertSource,
    val photo: AlertPhoto?,
    val ackedByName: String?,
    val closedByName: String? = null,
    val closedReason: CloseReason? = null,
    val closedAtMillis: Long? = null,
) {
    val isAcknowledged: Boolean get() = ackedByName != null

    /** 보호자가 [상황 종료]·[직접 신고]로 마무리했다 */
    val isClosed: Boolean get() = closedReason != null

    /**
     * 보호자 화면에 [상황 종료]·[직접 신고]를 보일까 (#275): 아직 마무리 안 했고 [CLOSE_WINDOW_MS] 안의 알림.
     * 시각을 아직 모르면(방금 만듦) 보인다. 오래된 알림으로 로봇카를 움직이지 않게 한다
     */
    fun canClose(nowMillis: Long): Boolean =
        !isClosed && (createdAtMillis == null || nowMillis - createdAtMillis < CLOSE_WINDOW_MS)

    companion object {
        /** 이 시간이 지난 알림에는 마무리 버튼을 보이지 않는다 */
        const val CLOSE_WINDOW_MS = 24 * 60 * 60 * 1000L
    }
}

/** 새 알림을 만들 때 넣는 값 (id·시각은 서버가 정한다) */
data class NewAlert(
    val moving: Boolean,
    val source: AlertSource,
    val photo: AlertPhoto?,
)

/** 알림을 다룰 때 생길 수 있는 문제 */
enum class AlertError(val message: String) {
    SEND_FAILED("응급 알림을 저장하지 못했어요. 인터넷 연결을 확인해 주세요."),
    ACK_FAILED("확인 표시를 하지 못했어요. 다시 시도해 주세요."),
    CLOSE_FAILED("상황을 마무리하지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요."),
}

/** 화면에 보여줄 글자 만들기. 안드로이드에 기대지 않아서 PC에서 테스트할 수 있다. */
object AlertFormat {
    private val TIME = DateTimeFormatter.ofPattern("M/d HH:mm")

    /** 1764223380000 → "11/27 14:03" (시각을 모르면 "방금") */
    fun time(millis: Long?, zone: ZoneId = ZoneId.systemDefault()): String =
        millis?.let { TIME.format(Instant.ofEpochMilli(it).atZone(zone)) } ?: "방금"

    fun moving(moving: Boolean): String = if (moving) "움직임 있음" else "움직임 없음"

    /** 보호자 화면 알림 제목. 확인 못 한 낙상 의심은 "쓰러짐 확인"이라고 하지 않는다 (#224) */
    fun title(name: String, source: AlertSource): String = when (source) {
        AlertSource.TEST -> "🚨 ${name}님 쓰러짐 확인 [테스트]"
        AlertSource.ROBOT -> "🚨 ${name}님 쓰러짐 확인"
        AlertSource.UNCHECKED -> "⚠ ${name}님 낙상 의심 (로봇카가 확인하지 못함)"
    }

    /** 제목 밑 한 줄: 시각 · 움직임. 확인 못 한 낙상 의심은 움직임을 모른다 (#224) */
    fun detail(alert: EmergencyAlert, zone: ZoneId = ZoneId.systemDefault()): String =
        time(alert.createdAtMillis, zone) + " · " + if (alert.source == AlertSource.UNCHECKED) {
            "로봇카가 꺼져 있거나 연결되지 않아 카메라로 보지 못했어요. 전화로 확인해 주세요"
        } else {
            moving(alert.moving)
        }

    /** 마무리한 뒤 카드에 남기는 한 줄. 아직이면 null (#275) */
    fun closed(alert: EmergencyAlert): String? {
        val who = alert.closedByName?.ifBlank { null } ?: "보호자"
        return when (alert.closedReason) {
            null -> null
            CloseReason.ENDED -> "✅ ${who}님이 상황을 종료했어요. 로봇카는 팔을 접고 집으로 가요"
            CloseReason.REPORTED -> "🚑 ${who}님이 119에 신고했어요 (시뮬레이션, 실제로 연락하지 않았어요). 로봇카는 팔을 접고 집으로 가요"
        }
    }
}
