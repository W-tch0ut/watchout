/**
 * index.js를 불러올 수 있는지와 내보내는 함수 이름 (문법 오류·빠진 괄호를 잡는다).
 * 2026-12-09: PR 충돌을 풀다 redeemInvite의 닫는 괄호가 빠졌는데, 다른 테스트는 index.js를 불러오지 않아 못 잡았다.
 * 불러오기만 하고 Firebase에 접속하지 않는다 (함수는 배포된 뒤에만 돈다).
 */
const test = require("node:test");
const assert = require("node:assert/strict");

test("index.js를 불러오면 서버 함수가 모두 있다", () => {
  const fns = require("./index");
  for (const name of [
    "sendFallPush",
    "petChat",
    "transcribe",
    "wakePatientForGuardianChat",
    "createInvite",
    "redeemInvite",
    "carVideoToken",
    "startLiveView",
    "stopLiveView",
    "cleanupLiveView",
  ]) {
    assert.ok(fns[name], `${name} 없음`);
  }
});
