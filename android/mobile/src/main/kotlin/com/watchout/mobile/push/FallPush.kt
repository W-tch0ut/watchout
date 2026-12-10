// 보호자 폰에 오는 낙상 푸시(FCM data 메시지) 한 건을 읽고 알림 글자를 만든다 (#77).
// 서버 firebase/functions/fallPush.js의 buildFallData와 키가 같아야 한다.
package com.watchout.mobile.push

/**
 * 보호자 폰에 오는 낙상 푸시 한 건 (#77).
 *
 * 서버(Cloud Function, `firebase/functions/fallPush.js`)가 FCM **data 메시지**로 보낸 값을 읽은 결과다.
 * data 메시지는 앱이 꺼져 있어도 [WatchOutMessagingService]가 받아서 직접 알림을 띄운다.
 *
 * 보내는 값 (모두 문자열. 서버의 buildFallData와 같다. 한쪽을 바꾸면 다른 쪽도 바꾼다)
 * - `type`: 항상 "fall_alert"
 * - `patientUid`, `alertId`: 어떤 알림인지 (Firestore `users/{patientUid}/alerts/{alertId}`)
 * - `patientName`: 보호자가 연결할 때 저장한 가족 이름
 * - `moving`: "true" / "false"
 * - `source`: "robot"(로봇카 확정) / "test"(환자 모드 테스트 버튼) / "unchecked"(로봇카가 확인하지 못한 낙상 의심, #224)
 *
 * 푸시에는 사진과 진단을 넣지 않는다. 사진은 앱(보호자 모드)에서만 본다 (CLAUDE.md 영상 보호).
 */
data class FallPush(
    val patientUid: String,
    val alertId: String,
    val patientName: String,
    val moving: Boolean?,
    val isTest: Boolean,
    val unchecked: Boolean = false,
) {
    /** 알림창 제목. 예) "🚨 김은진님 쓰러짐 확인" */
    val title: String
        get() = if (unchecked) {
            "⚠ ${patientName}님 낙상 의심 (로봇카가 확인하지 못함)"
        } else {
            "🚨 ${patientName}님 쓰러짐 확인" + if (isTest) " [테스트]" else ""
        }

    /** 알림창 본문. 움직임 여부만 적고 병명·원인은 적지 않는다 */
    val body: String
        get() = if (unchecked) {
            "로봇카에 연결되지 않아 카메라로 보지 못했어요. 전화로 확인해 주세요"
        } else {
            buildString {
                moving?.let { append(if (it) "움직임 있음 · " else "움직임 없음 · ") }
                append("눌러서 사진과 상황을 확인하세요")
            }
        }

    /** 같은 알림이 두 번 와도 알림창에는 한 줄만 보이게 하는 번호 */
    val notificationId: Int
        get() = "$patientUid/$alertId".hashCode()

    companion object {
        const val TYPE = "fall_alert"
        const val UNKNOWN_NAME = "가족"
        const val MAX_NAME = 20

        /** FCM data → [FallPush]. 낙상 푸시가 아니거나 꼭 필요한 값이 없으면 null (무시한다) */
        fun parse(data: Map<String, String>): FallPush? {
            if (data["type"] != TYPE) return null
            val patientUid = data["patientUid"]?.takeIf { it.isNotBlank() } ?: return null
            val alertId = data["alertId"]?.takeIf { it.isNotBlank() } ?: return null
            val name = data["patientName"]?.trim()?.take(MAX_NAME)?.takeIf { it.isNotEmpty() } ?: UNKNOWN_NAME
            val moving = when (data["moving"]) {
                "true" -> true
                "false" -> false
                else -> null
            }
            return FallPush(patientUid, alertId, name, moving, isTest = data["source"] == "test", unchecked = data["source"] == "unchecked")
        }
    }
}
