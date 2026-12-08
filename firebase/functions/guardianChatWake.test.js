/**
 * guardianChatWake.js 테스트: 보호자 질문 때 환자 폰을 깨우는 data 푸시 (#113).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). 가짜 값만 쓴다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const { buildWakeMessages, TYPE } = require("./guardianChatWake");

test("환자 폰 토큰마다 화면에 안 뜨는 data 푸시를 만든다", () => {
  const m = buildWakeMessages({ patientUid: "p1", chatId: "c1", tokens: ["t1", "t2"] });
  assert.equal(m.length, 2);
  assert.deepEqual(m[0].data, { type: TYPE, patientUid: "p1", chatId: "c1" });
  assert.equal(m[0].android.priority, "high");
  assert.equal("notification" in m[0], false); // 알림창에 띄우지 않는다
});

test("질문 내용·이름은 푸시에 넣지 않는다", () => {
  const [m] = buildWakeMessages({ patientUid: "p", chatId: "c", tokens: ["t"] });
  assert.deepEqual(Object.keys(m.data).sort(), ["chatId", "patientUid", "type"]);
});

test("토큰이 없거나 이상하면 보내지 않는다", () => {
  assert.deepEqual(buildWakeMessages({ patientUid: "p", chatId: "c", tokens: [] }), []);
  assert.deepEqual(buildWakeMessages({ patientUid: "p", chatId: "c", tokens: ["", null] }), []);
});
