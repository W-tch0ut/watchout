/**
 * video.js 테스트: 차 토큰·실시간 영상 판단 (#200). node --test 로 실행한다 (`npm test`).
 * Firebase를 부르지 않는다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const v = require("./video");

const NOW = 1_796_000_000_000;
const ts = (ms) => ({ toMillis: () => ms });
const alert = (o) => ({ kind: "fall", source: "robot", createdAt: ts(NOW - 60_000), ...o });

test("값은 docs/guardian-video.md와 같다", () => {
  assert.equal(v.TOKEN_WINDOW_MS, 10 * 60 * 1000);
  assert.equal(v.LIVE_WINDOW_MS, 24 * 3600 * 1000);
  assert.equal(v.LIVE_MS, 3 * 60 * 1000);
  assert.equal(v.MAX_FRAME_BYTES, 200 * 1024);
  assert.equal(v.MAX_CLIP_BYTES, 30 * 1024 * 1024);
});

test("요청 값: uid·알림 id만 받는다 (경로를 바꾸는 글자는 막음)", () => {
  assert.deepEqual(v.cleanTokenRequest({ alertId: "abcDEF123_-" }), { alertId: "abcDEF123_-" });
  for (const bad of [undefined, null, 3, "", "a/b", "../x", "a.b", "x".repeat(129), "a#b"]) {
    assert.throws(() => v.cleanTokenRequest({ alertId: bad }));
  }
  assert.throws(() => v.cleanTokenRequest(null));
  assert.deepEqual(v.cleanStartRequest({ patientUid: "p1", alertId: "a1", extra: 1 }), {
    patientUid: "p1",
    alertId: "a1",
  });
  assert.throws(() => v.cleanStartRequest({ patientUid: "p1" }));
  assert.deepEqual(v.cleanStopRequest({ patientUid: "p1" }), { patientUid: "p1" });
  assert.throws(() => v.cleanStopRequest({}));
});

test("시각: Timestamp·숫자를 받고 모르는 값은 NaN", () => {
  assert.equal(v.toMillis(ts(5)), 5);
  assert.equal(v.toMillis(7), 7);
  assert.ok(Number.isNaN(v.toMillis(undefined)));
  assert.ok(Number.isNaN(v.toMillis("123")));
  assert.ok(Number.isNaN(v.toMillis({ toMillis: () => { throw new Error("x"); } })));
});

test("차 토큰: 로봇카 확정 알림, 만든 지 10분 안만", () => {
  assert.equal(v.checkAlertForToken(alert(), NOW), null);
  assert.equal(v.checkAlertForToken(alert({ createdAt: NOW - v.TOKEN_WINDOW_MS }), NOW), null);
  assert.equal(v.checkAlertForToken(alert({ createdAt: NOW - v.TOKEN_WINDOW_MS - 1 }), NOW).code, "failed-precondition");
  for (const source of ["test", "unchecked", undefined]) {
    assert.equal(v.checkAlertForToken(alert({ source }), NOW).code, "failed-precondition");
  }
  assert.equal(v.checkAlertForToken(null, NOW).code, "failed-precondition");
  assert.equal(v.checkAlertForToken(alert({ createdAt: undefined }), NOW).code, "failed-precondition");
});

test("알림 시각이 서버보다 조금 앞서면 받고, 많이 앞서면 막는다", () => {
  assert.equal(v.checkAlertForToken(alert({ createdAt: NOW + 30_000 }), NOW), null);
  assert.notEqual(v.checkAlertForToken(alert({ createdAt: NOW + 120_000 }), NOW), null);
});

test("실시간 영상: 확정 뒤 24시간 안만", () => {
  assert.equal(v.checkAlertForLive(alert({ createdAt: ts(NOW - 23 * 3600 * 1000) }), NOW), null);
  assert.notEqual(v.checkAlertForLive(alert({ createdAt: ts(NOW - 25 * 3600 * 1000) }), NOW), null);
  assert.notEqual(v.checkAlertForLive(alert({ source: "test" }), NOW), null);
});

test("차 uid와 claims", () => {
  assert.equal(v.carUid("p1"), "car_p1");
  assert.deepEqual(v.carClaims("p1", "a1"), { car_patient: "p1", car_alert: "a1" });
});

test("보호자 이름: 없으면 '보호자', 길면 자름", () => {
  assert.equal(v.guardianName("  엄마 "), "엄마");
  assert.equal(v.guardianName(undefined), v.DEFAULT_GUARDIAN_NAME);
  assert.equal(v.guardianName("   "), v.DEFAULT_GUARDIAN_NAME);
  assert.equal(v.guardianName(3), v.DEFAULT_GUARDIAN_NAME);
  assert.equal(v.guardianName("가".repeat(50)).length, 20);
});

test("켜기: 내 칸은 지금 + 3분, 지난 보호자는 정리", () => {
  const viewers = v.viewersAfterStart({ old: NOW - 1, other: NOW + 10_000, junk: "x" }, "g1", NOW);
  assert.deepEqual(viewers, { other: NOW + 10_000, g1: NOW + v.LIVE_MS });
  assert.equal(v.liveUntil(NOW), NOW + v.LIVE_MS);
  assert.deepEqual(v.requestAfterStart(viewers, "엄마"), { until: NOW + v.LIVE_MS, by: "엄마" });
});

test("켜기: request.until은 보호자들 중 가장 늦은 값", () => {
  const viewers = { a: NOW + 200_000, b: NOW + 100_000 };
  assert.equal(v.requestAfterStart(viewers, "아빠").until, NOW + 200_000);
  assert.deepEqual(v.requestAfterStart({}, null), { until: 0, by: "보호자" });
  assert.deepEqual(v.activeViewers(null, NOW), {});
});

test("끄기: 혼자 보던 보호자가 끄면 until = 지금", () => {
  const r = v.requestAfterStop({ g1: NOW + 100_000 }, "g1", NOW);
  assert.deepEqual(r, { viewers: {}, request: { until: NOW, by: null }, nextViewer: null });
});

test("끄기: 다른 보호자가 남으면 그 보호자 끝 시각과 uid", () => {
  const r = v.requestAfterStop({ g1: NOW + 100_000, g2: NOW + 50_000, g3: NOW - 5 }, "g1", NOW);
  assert.deepEqual(r.viewers, { g2: NOW + 50_000 });
  assert.equal(r.request.until, NOW + 50_000);
  assert.equal(r.nextViewer, "g2");
});

test("끄기: 보지 않던 보호자가 꺼도 남은 사람은 그대로", () => {
  const r = v.requestAfterStop({ g2: NOW + 50_000 }, "g9", NOW);
  assert.equal(r.nextViewer, "g2");
  assert.deepEqual(v.viewersAfterStop(undefined, "g1", NOW), {});
});

test("가장 늦은 보호자: 숫자가 아닌 값은 건너뜀", () => {
  assert.deepEqual(v.latestViewer({ a: "x", b: 5, c: 9 }), { uid: "c", until: 9 });
  assert.equal(v.latestViewer(null), null);
});
