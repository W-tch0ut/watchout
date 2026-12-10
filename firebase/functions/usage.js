/**
 * 서버 함수 하루 사용 횟수 (#217) — 사용자(uid)마다 하루에 부를 수 있는 횟수를 센다.
 *
 * maxInstances는 "동시에 몇 개"만 막아서, 앱 하나가 밤새 petChat을 불러도(돈이 드는 OpenAI 호출) 막지 못했다.
 * 그래서 usage/{uid} 문서에 { day: "2026-12-09", petChat: 12, transcribe: 3 … }처럼 오늘 횟수를 세고,
 * 넘으면 resource-exhausted로 거절한다. 날짜는 한국 시각(UTC+9) 기준이라 자정에 다시 0부터 센다.
 * usage는 보안 규칙에 없어서(기본 거부) 앱은 읽지도 쓰지도 못하고, 서버(관리자 권한)만 쓴다.
 *
 * Firebase 없이 도는 순수 함수만 둔다. 실제 트랜잭션은 index.js의 takeQuota, 테스트는 usage.test.js.
 */

// ── 설정 (하루 횟수, CLAUDE.md "보안·개인정보"와 같게) ────────────

const DAILY_LIMITS = Object.freeze({
  petChat: 300, // 펫 채팅 AI. 하루 종일 말을 걸어도 넉넉하다
  transcribe: 100, // 🎤 바로 말하기 받아쓰기 (녹음 하나 = 한 번)
  createInvite: 30, // 초대 코드 만들기 (보호자는 5명까지)
  redeemInvite: 30, // 초대 코드 넣기 (틀린 코드는 따로 10분에 5번까지)
});

// 넘었을 때 앱에 보이는 말 (앱은 이 말을 그대로 보여 준다)
const LIMIT_MESSAGES = Object.freeze({
  petChat: "오늘은 펫과 이야기를 많이 했어요. 내일 다시 이야기해요. '이리 와', '멈춰' 같은 말은 계속 알아들어요",
  transcribe: "오늘은 말로 하기를 많이 썼어요. 내일 다시 써 주세요. 글자로 쓰면 계속 알아들어요",
  createInvite: "오늘은 초대 코드를 너무 많이 만들었어요. 내일 다시 해 주세요",
  redeemInvite: "오늘은 초대 코드를 너무 많이 넣었어요. 내일 다시 해 주세요",
});

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

/** 한국 시각 기준 날짜 "YYYY-MM-DD" */
function dayKey(nowMs) {
  return new Date(nowMs + KST_OFFSET_MS).toISOString().slice(0, 10);
}

/**
 * 한 번 더 써도 되나? 되면 저장할 문서도 돌려준다.
 * @param {object | undefined} doc 지금 usage/{uid} 문서 내용 (없으면 undefined)
 * @param {string} fn 함수 이름 (DAILY_LIMITS의 키)
 * @returns {{allowed: boolean, data: object | null, used: number, limit: number}}
 *   data는 merge로 저장할 값 (거절이면 null, 저장하지 않는다)
 */
function nextUsage(doc, fn, nowMs) {
  const limit = DAILY_LIMITS[fn];
  if (!Number.isInteger(limit)) throw new Error(`unknown function: ${fn}`);
  const day = dayKey(nowMs);
  // 날짜가 바뀌었으면 모든 함수 횟수를 0부터 다시 센다 (지난 날 칸은 지운다)
  const sameDay = doc?.day === day;
  const used = sameDay && Number.isInteger(doc?.[fn]) ? doc[fn] : 0;
  if (used >= limit) return { allowed: false, data: null, used, limit };
  const base = sameDay ? { ...doc } : { day };
  return { allowed: true, data: { ...base, day, [fn]: used + 1 }, used: used + 1, limit };
}

module.exports = { nextUsage, dayKey, DAILY_LIMITS, LIMIT_MESSAGES };
