/**
 * 보호자 질문 → 환자 폰 깨우기 (#113). Firebase 없이 도는 순수 함수만 둔다 (테스트하기 쉽게).
 * 실제 발송은 index.js의 wakePatientForGuardianChat. 테스트는 guardianChatWake.test.js.
 *
 * 보호자가 채팅으로 로봇카에게 가족 상태를 물으면(users/{환자}/guardianChats/{id} 생성),
 * 환자 폰에 **화면에 안 뜨는 data 푸시**를 보내 앱이 꺼져 있어도 깨워서 답을 쓰게 한다.
 * 폰 쪽 android/mobile/.../push/WatchOutMessagingService.kt 가 type을 보고 처리한다. 한쪽을 바꾸면 다른 쪽도.
 * 푸시에는 질문 내용·이름을 넣지 않는다 (폰이 서버에서 직접 읽는다).
 */

const TYPE = "guardian_chat";

/**
 * 환자 폰 토큰마다 보낼 FCM 메시지 (data만, 높은 우선순위: 앱이 꺼져 있어도 바로 깨운다)
 * @param {{patientUid: string, chatId: string, tokens: string[]}} p
 */
function buildWakeMessages({ patientUid, chatId, tokens }) {
  return (tokens || [])
    .filter((t) => typeof t === "string" && t.length > 0)
    .map((token) => ({
      token,
      data: { type: TYPE, patientUid: String(patientUid), chatId: String(chatId) },
      android: { priority: "high", ttl: 60 * 1000 }, // 1분 지나면 의미 없다 (보호자는 20초만 기다린다)
    }));
}

module.exports = { buildWakeMessages, TYPE };
