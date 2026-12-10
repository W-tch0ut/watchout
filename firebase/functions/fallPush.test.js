/**
 * fallPush.js 테스트: 응급 푸시 data·메시지 만들기, 못 쓰는 토큰 고르기 (#77).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). 가짜 값만 쓴다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const { buildFallData, buildMessages, deadTokens, failureCodes, UNKNOWN_NAME } = require("./fallPush");

test("로봇 알림 → 문자열 data, 움직임 포함", () => {
  const data = buildFallData({
    patientUid: "p1",
    alertId: "a1",
    alert: { kind: "fall", source: "robot", moving: false, photo: Buffer.from("jpeg") },
    patientName: "김은진",
  });
  assert.deepEqual(data, {
    type: "fall_alert",
    patientUid: "p1",
    alertId: "a1",
    patientName: "김은진",
    source: "robot",
    moving: "false",
  });
});

test("사진은 푸시에 넣지 않는다", () => {
  const data = buildFallData({ patientUid: "p", alertId: "a", alert: { photo: Buffer.from("x") } });
  assert.equal("photo" in data, false);
  for (const v of Object.values(data)) assert.equal(typeof v, "string");
});

test("이름이 없으면 '가족', 너무 길면 20자로 자른다", () => {
  assert.equal(buildFallData({ patientUid: "p", alertId: "a", alert: {} }).patientName, UNKNOWN_NAME);
  const long = "가".repeat(30);
  assert.equal(buildFallData({ patientUid: "p", alertId: "a", alert: {}, patientName: long }).patientName.length, 20);
});

test("로봇카가 확인하지 못한 낙상 의심은 source unchecked, 움직임은 안 넣음 (#224)", () => {
  const data = buildFallData({ patientUid: "p", alertId: "a", alert: { source: "unchecked", moving: false } });
  assert.equal(data.source, "unchecked");
  assert.equal(data.moving, undefined);
});

test("모르는 source는 robot", () => {
  assert.equal(buildFallData({ patientUid: "p", alertId: "a", alert: { source: "x" } }).source, "robot");
});

test("테스트 알림은 source test", () => {
  assert.equal(buildFallData({ patientUid: "p", alertId: "a", alert: { source: "test" } }).source, "test");
});

test("보호자마다, 토큰마다 메시지 하나", () => {
  const messages = buildMessages({
    patientUid: "p",
    alertId: "a",
    alert: { moving: true },
    guardians: [
      { name: "엄마", tokens: ["t1", "t2"] },
      { name: "김은진", tokens: [] },
      { name: undefined, tokens: ["t3"] },
    ],
  });
  assert.deepEqual(messages.map((m) => m.token), ["t1", "t2", "t3"]);
  assert.equal(messages[0].data.patientName, "엄마");
  assert.equal(messages[2].data.patientName, UNKNOWN_NAME);
  assert.equal(messages[0].android.priority, "high");
});

test("못 쓰는 토큰만 고른다", () => {
  const messages = [{ token: "ok" }, { token: "gone" }, { token: "busy" }];
  const responses = [
    { success: true },
    { success: false, error: { code: "messaging/registration-token-not-registered" } },
    { success: false, error: { code: "messaging/internal-error" } },
  ];
  assert.deepEqual(deadTokens(messages, responses), ["gone"]);
});

test("실패 까닭은 오류 코드별 개수만 남긴다 (토큰은 안 남김)", () => {
  const responses = [
    { success: true },
    { success: false, error: { code: "messaging/third-party-auth-error" } },
    { success: false, error: { code: "messaging/third-party-auth-error" } },
    { success: false },
  ];
  assert.deepEqual(failureCodes(responses), { "messaging/third-party-auth-error": 2, unknown: 1 });
  assert.deepEqual(failureCodes([{ success: true }]), {});
});

test("환자가 앱에서 정한 지금 이름을 연결 때 저장한 이름보다 먼저 쓴다", () => {
  const guardians = [{ name: "옛 이름", tokens: ["t1"] }, { tokens: ["t2"] }];
  const alert = { kind: "fall" };
  const now = buildMessages({ patientUid: "p", alertId: "a", alert, patientName: " 김왓챳 ", guardians });
  assert.deepEqual(now.map((m) => m.data.patientName), ["김왓챳", "김왓챳"]);

  // 지금 이름이 없으면 연결 때 이름, 그것도 없으면 "가족"
  const old = buildMessages({ patientUid: "p", alertId: "a", alert, patientName: "  ", guardians });
  assert.deepEqual(old.map((m) => m.data.patientName), ["옛 이름", UNKNOWN_NAME]);
});
