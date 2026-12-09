/**
 * usage.js 테스트: 서버 함수 하루 사용 횟수 세기 (#217).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). Firebase를 부르지 않는다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const { nextUsage, dayKey, DAILY_LIMITS, LIMIT_MESSAGES } = require("./usage");

// 2026-12-09 12:00 한국 시각
const NOON = Date.UTC(2026, 11, 9, 3, 0, 0);

test("날짜는 한국 시각: 한국 자정이 지나면 다음 날", () => {
  assert.equal(dayKey(NOON), "2026-12-09");
  assert.equal(dayKey(Date.UTC(2026, 11, 9, 14, 59, 59)), "2026-12-09"); // 23:59:59 KST
  assert.equal(dayKey(Date.UTC(2026, 11, 9, 15, 0, 0)), "2026-12-10"); // 00:00 KST
});

test("처음 부르면 1, 그다음 2", () => {
  const first = nextUsage(undefined, "petChat", NOON);
  assert.deepEqual(first, { allowed: true, data: { day: "2026-12-09", petChat: 1 }, used: 1, limit: DAILY_LIMITS.petChat });
  const second = nextUsage(first.data, "petChat", NOON);
  assert.equal(second.data.petChat, 2);
});

test("함수마다 따로 센다", () => {
  const r = nextUsage({ day: "2026-12-09", petChat: 5 }, "transcribe", NOON);
  assert.deepEqual(r.data, { day: "2026-12-09", petChat: 5, transcribe: 1 });
});

test("하루 한도에 닿으면 거절하고 저장하지 않는다", () => {
  const limit = DAILY_LIMITS.transcribe;
  const ok = nextUsage({ day: "2026-12-09", transcribe: limit - 1 }, "transcribe", NOON);
  assert.equal(ok.allowed, true);
  const no = nextUsage(ok.data, "transcribe", NOON);
  assert.deepEqual(no, { allowed: false, data: null, used: limit, limit });
});

test("날이 바뀌면 모두 0부터 (지난 날 칸은 지운다)", () => {
  const r = nextUsage({ day: "2026-12-08", petChat: 300, transcribe: 100 }, "petChat", NOON);
  assert.deepEqual(r.data, { day: "2026-12-09", petChat: 1 });
});

test("숫자가 아닌 값은 0으로 본다, 모르는 함수는 오류", () => {
  assert.equal(nextUsage({ day: "2026-12-09", petChat: "999" }, "petChat", NOON).data.petChat, 1);
  assert.throws(() => nextUsage(undefined, "nope", NOON));
});

test("한도는 정한 값, 넘었을 때 한국어 안내가 있다", () => {
  assert.equal(DAILY_LIMITS.petChat, 300);
  assert.equal(DAILY_LIMITS.transcribe, 100);
  for (const fn of Object.keys(DAILY_LIMITS)) assert.ok(LIMIT_MESSAGES[fn]?.length > 0, fn);
});
