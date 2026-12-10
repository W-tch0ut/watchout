/**
 * 가족 응급 푸시에 들어갈 내용 만들기 (#77). Firebase 없이 돌아가는 순수 함수만 둔다 (테스트하기 쉽게).
 * 실제 발송은 index.js의 sendFallPush. 테스트는 fallPush.test.js.
 *
 * 폰 쪽 android/mobile/.../push/FallPush.kt 의 parse()와 짝이다. 한쪽을 바꾸면 다른 쪽도 바꾼다.
 * 푸시에는 사진·진단을 넣지 않는다. 사진은 앱(보호자 모드)에서만 본다 (CLAUDE.md 영상 보호).
 */

// ── 설정 ──────────────────────────────────────────────

const TYPE = "fall_alert";
const UNKNOWN_NAME = "가족";
const MAX_NAME = 20;

// 토큰이 더 이상 쓸 수 없다는 뜻의 FCM 오류. 이런 토큰은 지운다 (앱을 지웠거나 로그아웃 없이 폰을 바꿈).
const DEAD_TOKEN_ERRORS = new Set([
  "messaging/registration-token-not-registered",
  "messaging/invalid-registration-token",
]);

// ── 메시지 만들기 ─────────────────────────────────────

/** 알림 문서의 source → 푸시 source. "test"·"unchecked"(로봇카가 확인하지 못한 낙상 의심, #224) 말고는 "robot" */
function sourceOf(alert) {
  const s = alert && alert.source;
  return s === "test" || s === "unchecked" ? s : "robot";
}

/**
 * 알림 문서 → FCM data (값은 모두 문자열이어야 한다).
 * @param {{patientUid: string, alertId: string, alert: object, patientName?: string}} p
 */
function buildFallData({ patientUid, alertId, alert, patientName }) {
  const name = String(patientName || "").trim().slice(0, MAX_NAME) || UNKNOWN_NAME;
  const data = {
    type: TYPE,
    patientUid: String(patientUid),
    alertId: String(alertId),
    patientName: name,
    source: sourceOf(alert),
  };
  // 확인 못 한 낙상 의심(#224)은 움직임을 모른다 (문서의 moving은 규칙 때문에 넣은 false)
  if (alert && typeof alert.moving === "boolean" && data.source !== "unchecked") data.moving = String(alert.moving);
  return data;
}

/**
 * 보호자들에게 보낼 FCM 메시지 목록.
 * 이름은 환자가 앱에서 정한 지금 이름(`users/{환자}.name`, 앱 화면과 같음)을 먼저 쓴다 (#77).
 * 없으면 보호자가 연결할 때 저장한 이름(`users/{보호자}/patients/{환자}.name`)을 쓴다. 이건 연결한 순간의
 * 이름이라, 그 뒤 환자가 이름을 바꾸면 옛 이름이 남는다 (2026-12-08 실제로 겪음).
 * @param {{patientUid: string, alertId: string, alert: object, patientName?: string,
 *          guardians: {name?: string, tokens: string[]}[]}} p
 */
function buildMessages({ patientUid, alertId, alert, patientName, guardians }) {
  const messages = [];
  const current = String(patientName || "").trim();
  for (const g of guardians) {
    const data = buildFallData({ patientUid, alertId, alert, patientName: current || g.name });
    for (const token of g.tokens) {
      // android.priority high: 잠든 폰도 바로 깨운다. data만 보내서 앱이 직접 알림을 띄운다.
      messages.push({ token, data, android: { priority: "high", ttl: 60 * 60 * 1000 } });
    }
  }
  return messages;
}

// ── 보낸 뒤 정리 ──────────────────────────────────────

/**
 * sendEach 결과에서 지워야 할 토큰 고르기.
 * @param {{token: string}[]} messages 보낸 순서대로
 * @param {{success: boolean, error?: {code?: string}}[]} responses
 */
function deadTokens(messages, responses) {
  const dead = [];
  responses.forEach((r, i) => {
    if (!r.success && r.error && DEAD_TOKEN_ERRORS.has(r.error.code)) dead.push(messages[i].token);
  });
  return dead;
}

/**
 * 실패한 응답의 오류 코드 세기 (로그용). 토큰은 넣지 않는다.
 * @param {{success: boolean, error?: {code?: string}}[]} responses
 * @returns {Object<string, number>} 예) {"messaging/third-party-auth-error": 1}
 */
function failureCodes(responses) {
  const codes = {};
  responses.forEach((r) => {
    if (r.success) return;
    const code = r.error?.code ?? "unknown";
    codes[code] = (codes[code] ?? 0) + 1;
  });
  return codes;
}

module.exports = { TYPE, UNKNOWN_NAME, buildFallData, buildMessages, deadTokens, failureCodes };
