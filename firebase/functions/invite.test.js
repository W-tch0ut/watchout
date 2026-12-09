/**
 * invite.js 테스트: 초대 코드 검사, 만료, 틀린 시도 세기·막기, 연결 문서 모양 (#50, #138, #217).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). Firebase를 부르지 않고 가짜 값만 쓴다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const {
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
} = require("./invite");

const NOW = 1_800_000_000_000;
const invite = (o = {}) => ({ patientUid: "p1", patientName: "홍길동", guardianId: "g1", createdAtMs: NOW - 1000, ...o });

test("코드 받기: 6자리 숫자만, 빈칸·하이픈은 빼고, 이름은 1~20자", () => {
  assert.deepEqual(cleanRedeemRequest({ code: "123 456", guardianName: " 엄마 " }), { code: "123456", guardianName: "엄마" });
  assert.equal(cleanRedeemRequest({ code: "123-456", guardianName: "가".repeat(50) }).guardianName.length, 20);
  for (const code of ["12345", "1234567", "abcdef", "", undefined, 123456]) {
    assert.throws(() => cleanRedeemRequest({ code, guardianName: "엄마" }));
  }
  assert.throws(() => cleanRedeemRequest({ code: "123456", guardianName: "   " }));
  assert.throws(() => cleanRedeemRequest(null));
});

test("초대 만들기: 보호자 id는 문서 이름으로 쓸 수 있어야 하고, 이름이 있어야 한다", () => {
  assert.deepEqual(cleanCreateRequest({ guardianId: "abc", patientName: "홍길동" }), { guardianId: "abc", patientName: "홍길동" });
  for (const guardianId of ["", "a/b", ".", "..", "x".repeat(129), 3, undefined]) {
    assert.throws(() => cleanCreateRequest({ guardianId, patientName: "홍길동" }));
  }
  assert.throws(() => cleanCreateRequest({ guardianId: "abc", patientName: "" }));
});

test("코드는 늘 6자리 (앞자리 0도 채운다)", () => {
  assert.equal(generateCode(() => 7), "000007");
  assert.equal(generateCode(() => 999_999), "999999");
  for (let i = 0; i < 50; i++) assert.match(generateCode(), /^[0-9]{6}$/);
});

test("새 코드 전에 지울 것: 같은 보호자에게 만든 예전 코드 + 만료된 코드", () => {
  const list = [
    { code: "111111", guardianId: "g1", createdAtMs: NOW - 1000 }, // 같은 보호자 → 지움
    { code: "222222", guardianId: "g2", createdAtMs: NOW - 1000 }, // 다른 보호자, 유효 → 남김
    { code: "333333", guardianId: "g3", createdAtMs: NOW - INVITE_VALID_MS }, // 만료 → 지움
    { code: "444444", guardianId: "g4" }, // 시각 없음 → 만료로 봄
  ];
  assert.deepEqual(staleInvites(list, "g1", NOW), ["111111", "333333", "444444"]);
});

test("만료: 10분이 되는 순간부터, 시각이 없으면 만료", () => {
  assert.equal(isExpired(NOW - INVITE_VALID_MS + 1, NOW), false);
  assert.equal(isExpired(NOW - INVITE_VALID_MS, NOW), true);
  assert.equal(isExpired(undefined, NOW), true);
});

test("코드 검사: 없음·본인 코드·만료·정상", () => {
  assert.equal(checkInvite(null, "g", NOW), REASON.notFound);
  assert.equal(checkInvite({}, "g", NOW), REASON.notFound);
  assert.equal(checkInvite(invite(), "p1", NOW), REASON.self);
  assert.equal(checkInvite(invite({ createdAtMs: NOW - INVITE_VALID_MS }), "g", NOW), REASON.expired);
  assert.equal(checkInvite(invite(), "g", NOW), null);
});

test("틀린 시도로 세는 것: 없는 코드·만료된 코드 (내 코드는 세지 않는다)", () => {
  assert.equal(countsAsFailure(REASON.notFound), true);
  assert.equal(countsAsFailure(REASON.expired), true);
  assert.equal(countsAsFailure(REASON.self), false);
  assert.equal(countsAsFailure(null), false);
});

test("10분 안에 5번 틀리면 막고, 처음 틀린 때부터 10분이 지나면 풀린다", () => {
  let a = null;
  for (let i = 0; i < MAX_FAILED_TRIES; i++) {
    assert.equal(isLocked(a, NOW + i), false);
    a = recordFailure(a, NOW + i);
  }
  assert.deepEqual(a, { failures: MAX_FAILED_TRIES, windowStartMs: NOW });
  assert.equal(isLocked(a, NOW + 10), true);
  assert.equal(isLocked(a, NOW + FAIL_WINDOW_MS - 1), true);
  assert.equal(isLocked(a, NOW + FAIL_WINDOW_MS), false);
  // 창이 지난 뒤 다시 틀리면 1부터 센다
  assert.deepEqual(recordFailure(a, NOW + FAIL_WINDOW_MS), { failures: 1, windowStartMs: NOW + FAIL_WINDOW_MS });
});

test("이상한 기록(숫자가 아님)은 없는 것으로 본다", () => {
  assert.equal(isLocked({ failures: "9", windowStartMs: NOW }, NOW), false);
  assert.deepEqual(recordFailure({ failures: 3 }, NOW), { failures: 1, windowStartMs: NOW });
});

test("안 되는 까닭마다 앱에 돌려줄 오류 코드·한국어 안내가 있다", () => {
  for (const reason of Object.values(REASON)) {
    assert.ok(REDEEM_ERRORS[reason], reason);
    assert.ok(REDEEM_ERRORS[reason].message.length > 0);
  }
  assert.equal(REDEEM_ERRORS[REASON.tooMany].code, "resource-exhausted");
});

test("연결 문서: 앱이 전에 쓰던 것과 같은 필드만", () => {
  const ts = { server: true };
  const docs = buildLinkDocs({ invite: invite(), code: "123456", guardianName: "엄마", serverTime: ts });
  assert.deepEqual(docs.link, { guardianId: "g1", guardianName: "엄마", inviteCode: "123456", linkedAt: ts });
  assert.deepEqual(docs.patient, { name: "홍길동", linkedAt: ts });
});
