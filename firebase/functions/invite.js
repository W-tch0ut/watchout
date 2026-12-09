/**
 * 환자 ↔ 보호자 초대 코드 (#50, #138, #217) — 서버에서만 만들고 서버에서만 쓴다.
 *
 * 전에는 폰이 invites/{코드}를 직접 읽고 연결 문서를 썼다. 그러면 로그인한 누구나 6자리 코드를
 * 하나씩 넣어 볼 수 있었고(횟수 제한 없음), 맞히면 남의 보호자로 연결돼 응급 사진을 볼 수 있었다.
 * 폰이 코드를 만들 때도 "이 코드는 이미 있어요"(거절)로 살아 있는 코드를 알아낼 수 있었다.
 * 그래서 초대 만들기(createInvite)·쓰기(redeemInvite) 모두 서버 함수가 하고,
 * 틀린 코드는 사용자(uid)마다 세어 10분에 5번을 넘으면 잠시 막는다.
 *
 * 여기에는 Firebase 없이 도는 순수 함수만 둔다. 실제 읽기·쓰기는 index.js, 테스트는 invite.test.js.
 * 앱 쪽 같은 값: android/mobile/.../link/LinkModels.kt (InviteCode, LinkError).
 */
const crypto = require("node:crypto");

// ── 설정 ──────────────────────────────────────────────

const CODE_LENGTH = 6;
const CODE_PATTERN = /^[0-9]{6}$/;
const INVITE_VALID_MS = 10 * 60 * 1000; // 코드는 만든 뒤 10분 동안만 쓸 수 있다
const MAX_FAILED_TRIES = 5; // 틀린 코드를 이만큼 넣으면
const FAIL_WINDOW_MS = 10 * 60 * 1000; // 이 시간 동안(처음 틀린 때부터) 더 넣어 볼 수 없다
const CREATE_TRIES = 5; // 새 코드가 이미 있는 코드와 겹치면 다시 뽑는 횟수
const MAX_NAME = 20; // 앱의 이름 규칙(1~20자)과 같다
const MAX_ID = 128;

// 앱이 오류를 구별하는 이름 (HttpsError details.reason). 앱 LinkError와 짝이 맞아야 한다
const REASON = {
  notFound: "not_found",
  expired: "expired",
  self: "self",
  tooMany: "too_many",
};

// 안 되는 까닭 → 앱에 돌려줄 HttpsError 코드와 한국어 안내 (앱 LinkError 안내와 같은 말)
const REDEEM_ERRORS = Object.freeze({
  [REASON.notFound]: { code: "not-found", message: "코드가 없거나 이미 사용됐어요. 새 코드를 받아 주세요." },
  [REASON.expired]: { code: "failed-precondition", message: "코드가 만료됐어요(10분). 새 코드를 받아 주세요." },
  [REASON.self]: { code: "failed-precondition", message: "본인이 만든 코드는 입력할 수 없어요." },
  [REASON.tooMany]: {
    code: "resource-exhausted",
    message: "틀린 코드를 너무 많이 넣었어요. 10분 뒤에 다시 해 주세요.",
  },
});

// ── 요청 검사 ─────────────────────────────────────────

/** 이름: 앞뒤 공백을 빼고 1~20자. 틀리면 Error */
function cleanName(v, label) {
  const s = typeof v === "string" ? v.trim() : "";
  if (!s) throw new Error(`${label} is empty`);
  return s.slice(0, MAX_NAME);
}

/** 문서 이름으로 쓸 id: '/'가 없고 1~128자. 틀리면 Error */
function cleanId(v, label) {
  const s = typeof v === "string" ? v : "";
  if (!s || s.length > MAX_ID || s.includes("/") || s === "." || s === "..") throw new Error(`${label} is invalid`);
  return s;
}

/** 환자가 초대를 만들 때: { guardianId, patientName } */
function cleanCreateRequest(data) {
  return {
    guardianId: cleanId(data?.guardianId, "guardianId"),
    patientName: cleanName(data?.patientName, "patientName"),
  };
}

/** 보호자가 코드를 쓸 때: { code, guardianName }. "123 456"처럼 넣어도 숫자만 남긴다 */
function cleanRedeemRequest(data) {
  const code = (typeof data?.code === "string" ? data.code : "").replace(/[^0-9]/g, "");
  if (!CODE_PATTERN.test(code)) throw new Error("code must be 6 digits");
  return { code, guardianName: cleanName(data?.guardianName, "guardianName") };
}

// ── 코드 만들기 ───────────────────────────────────────

/** 000000~999999 중 하나. 예측할 수 없는 난수(crypto.randomInt)를 쓴다 */
function generateCode(randomInt = crypto.randomInt) {
  return String(randomInt(0, 1_000_000)).padStart(CODE_LENGTH, "0");
}

/**
 * 새 코드를 만들기 전에 지울 내 예전 초대: 만료된 것(#78)과 같은 보호자 연락처 앞으로 만든 것(#138).
 * @param {{code: string, guardianId?: string, createdAtMs?: number}[]} invites 이 환자가 만든 초대들
 * @returns {string[]} 지울 코드
 */
function staleInvites(invites, guardianId, nowMs) {
  return invites.filter((i) => i.guardianId === guardianId || isExpired(i.createdAtMs, nowMs)).map((i) => i.code);
}

// ── 코드 쓰기 ─────────────────────────────────────────

/** 만든 시각(ms)이 없거나 10분이 지났으면 만료 */
function isExpired(createdAtMs, nowMs) {
  return !Number.isFinite(createdAtMs) || nowMs - createdAtMs >= INVITE_VALID_MS;
}

/**
 * 이 코드로 연결해도 되나?
 * @param {{patientUid?: string, createdAtMs?: number} | null} invite 코드 문서(없으면 null)
 * @returns {string | null} 안 되는 까닭(REASON 값) 또는 null(된다)
 */
function checkInvite(invite, guardianUid, nowMs) {
  if (!invite || typeof invite.patientUid !== "string" || !invite.patientUid) return REASON.notFound;
  if (invite.patientUid === guardianUid) return REASON.self;
  if (isExpired(invite.createdAtMs, nowMs)) return REASON.expired;
  return null;
}

/** 이 까닭이면 "틀린 시도"로 센다 (내 코드를 넣은 것은 맞히기가 아니라 세지 않는다) */
function countsAsFailure(reason) {
  return reason === REASON.notFound || reason === REASON.expired;
}

/**
 * 틀린 시도 기록 { failures, windowStartMs } 이 지금도 살아 있나 (처음 틀린 때부터 10분).
 * 없거나 지났으면 null (처음부터 다시 센다).
 */
function activeAttempts(attempts, nowMs) {
  if (!attempts || !Number.isFinite(attempts.windowStartMs) || !Number.isFinite(attempts.failures)) return null;
  if (nowMs - attempts.windowStartMs >= FAIL_WINDOW_MS) return null;
  return attempts;
}

/** 지금 막혀 있나 (10분 안에 이미 5번 틀림) */
function isLocked(attempts, nowMs) {
  const a = activeAttempts(attempts, nowMs);
  return a !== null && a.failures >= MAX_FAILED_TRIES;
}

/** 한 번 더 틀렸을 때 저장할 기록 */
function recordFailure(attempts, nowMs) {
  const a = activeAttempts(attempts, nowMs);
  return a ? { failures: a.failures + 1, windowStartMs: a.windowStartMs } : { failures: 1, windowStartMs: nowMs };
}

/**
 * 연결에 쓸 두 문서. 전에 앱이 쓰던 것과 **같은 위치·같은 필드**라 앱 화면과 보안 규칙이 그대로 돈다.
 * - users/{환자}/links/{보호자 uid}: guardianId, guardianName, inviteCode, linkedAt
 * - users/{보호자}/patients/{환자 uid}: name, linkedAt
 * @param {*} serverTime FieldValue.serverTimestamp() (테스트에서는 아무 값)
 */
function buildLinkDocs({ invite, code, guardianName, serverTime }) {
  return {
    link: { guardianId: String(invite.guardianId ?? ""), guardianName, inviteCode: code, linkedAt: serverTime },
    patient: { name: String(invite.patientName ?? ""), linkedAt: serverTime },
  };
}

module.exports = {
  cleanCreateRequest,
  cleanRedeemRequest,
  generateCode,
  staleInvites,
  isExpired,
  checkInvite,
  countsAsFailure,
  isLocked,
  recordFailure,
  buildLinkDocs,
  REASON,
  REDEEM_ERRORS,
  INVITE_VALID_MS,
  MAX_FAILED_TRIES,
  FAIL_WINDOW_MS,
  CREATE_TRIES,
};
