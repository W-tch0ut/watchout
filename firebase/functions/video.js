/**
 * 보호자 응급 영상 (#200) — 서버 함수 carVideoToken·startLiveView·stopLiveView의 판단만 모은다.
 *
 * 흐름과 값은 docs/guardian-video.md가 기준이다.
 * - carVideoToken: 쓰러짐 확정 알림(source "robot"·"test", 만든 지 10분 안)의 환자 본인이 부르면
 *   차가 그 환자·그 알림 칸에만 쓸 수 있는 사용자 지정 토큰을 만든다.
 * - startLiveView / stopLiveView: 연결된 보호자가 실시간 영상(최대 3분)을 켜고 끈다.
 *   Realtime Database live/{환자}/viewers/{보호자} = 끝나는 시각(ms), live/{환자}/request = {until, by}.
 *   보는 보호자는 live/{환자}/drive에 조이스틱 값을 쓰고(규칙이 검사, #205), 아무도 안 보면 stopLiveView가 지운다.
 *   viewers를 바꿀 때마다 viewers._rev를 하나 올리고 request에도 rev를 넣어, 늦게 도착한 옛 request 쓰기가
 *   새 것을 덮지 않게 한다 (#258, 켜기·끄기가 겹칠 때).
 * - cleanupLiveView(10분마다): 끝난 실시간 영상의 frame·drive를 지운다 (차가 꺼져 못 지웠을 때, #258).
 * Firebase 없이 테스트할 수 있게 순수 함수만 둔다. 실제 호출은 index.js, 테스트는 video.test.js.
 */

// ── 설정 (docs/guardian-video.md와 같은 값) ─────────────

const TOKEN_WINDOW_MS = 10 * 60 * 1000; // 확정 알림을 만든 뒤 이만큼 안에만 차 토큰을 준다
const LIVE_WINDOW_MS = 24 * 3600 * 1000; // 확정 뒤 이만큼 안에만 실시간 영상을 켤 수 있다
const LIVE_MS = 3 * 60 * 1000; // 한 번 켜면 최대 3분
// 영상(차 토큰·실시간)을 쓸 수 있는 알림 source. 앱 VideoButtons.SOURCES와 같다 (test는 시연용, 2026-12-16)
const VIDEO_SOURCES = ["robot", "test"];
const CLOCK_SKEW_MS = 60 * 1000; // 알림 시각이 서버 시계보다 이만큼까지 앞서도 받아 준다
const MAX_FRAME_BYTES = 200 * 1024; // 실시간 JPEG 한 장 (database.rules.json과 같음)
const MAX_CLIP_BYTES = 30 * 1024 * 1024; // 출동 영상 (storage.rules와 같음)
const CAR_SESSION_MS = 24 * 3600 * 1000; // 차가 토큰으로 로그인한 뒤 이만큼만 규칙이 받는다 (auth_time, #258)
const CAR_UID_PREFIX = "car_";
const REV_KEY = "_rev"; // viewers 안의 바뀐 횟수 (보호자 uid가 아님)
const CLEANUP_GRACE_MS = 60 * 1000; // 끝난 뒤 이만큼 기다렸다 정리한다 (차가 먼저 지울 시간)
const DEFAULT_GUARDIAN_NAME = "보호자";
const MAX_NAME = 20;

// Firebase uid·Firestore 문서 id만 받는다 ("/"·"." 등이 섞이면 다른 칸을 가리킬 수 있다)
const ID_PATTERN = /^[A-Za-z0-9_-]{1,128}$/;

// ── 값 검사 ────────────────────────────────────────────

/** id 하나를 검사한다. 틀리면 Error (index.js가 invalid-argument로 바꾼다) */
function cleanId(value, name) {
  if (typeof value !== "string" || !ID_PATTERN.test(value)) throw new Error(`${name} is invalid`);
  return value;
}

/** carVideoToken({alertId}) */
function cleanTokenRequest(data) {
  return { alertId: cleanId(data?.alertId, "alertId") };
}

/** startLiveView({patientUid, alertId}) */
function cleanStartRequest(data) {
  return { patientUid: cleanId(data?.patientUid, "patientUid"), alertId: cleanId(data?.alertId, "alertId") };
}

/** stopLiveView({patientUid}) */
function cleanStopRequest(data) {
  return { patientUid: cleanId(data?.patientUid, "patientUid") };
}

/** Firestore Timestamp({toMillis}) 또는 숫자(ms) → ms. 모르면 NaN */
function toMillis(value) {
  if (typeof value === "number") return value;
  if (value && typeof value.toMillis === "function") {
    try {
      return value.toMillis();
    } catch {
      return NaN;
    }
  }
  return NaN;
}

/**
 * 알림이 영상에 쓸 수 있는지. 되면 null, 안 되면 {code, message} (index.js가 HttpsError로 바꾼다).
 * 로봇카가 확정한 알림(source "robot")과 시험 알림("test", 시연용, 2026-12-16 사용자 결정)만 된다.
 * "unchecked"(로봇카가 확인 못 한 낙상 의심) 등은 영상이 없다.
 */
function checkAlert(alert, nowMs, maxAgeMs) {
  if (!alert || typeof alert !== "object") {
    return { code: "failed-precondition", message: "알림을 찾을 수 없어요" };
  }
  if (!VIDEO_SOURCES.includes(alert.source)) {
    return { code: "failed-precondition", message: "로봇카가 확인한 알림만 영상이 있어요" };
  }
  const createdAt = toMillis(alert.createdAt);
  if (!Number.isFinite(createdAt)) {
    return { code: "failed-precondition", message: "알림 시각을 알 수 없어요" };
  }
  const age = nowMs - createdAt;
  if (age < -CLOCK_SKEW_MS || age > maxAgeMs) {
    return { code: "failed-precondition", message: "영상을 볼 수 있는 시간이 지났어요" };
  }
  return null;
}

/** carVideoToken: 확정 알림을 만든 지 10분 안 */
function checkAlertForToken(alert, nowMs) {
  return checkAlert(alert, nowMs, TOKEN_WINDOW_MS);
}

/** startLiveView: 확정 뒤 24시간 안 */
function checkAlertForLive(alert, nowMs) {
  return checkAlert(alert, nowMs, LIVE_WINDOW_MS);
}

// ── 차 토큰 ────────────────────────────────────────────

/** 차가 쓰는 Firebase uid. 환자마다 하나 (보안 규칙은 uid가 아니라 claims를 본다) */
function carUid(patientUid) {
  return CAR_UID_PREFIX + patientUid;
}

/** 사용자 지정 토큰의 추가 값. 보안 규칙이 이 값으로 그 환자·그 알림 칸에만 쓰게 한다 */
function carClaims(patientUid, alertId) {
  return { car_patient: patientUid, car_alert: alertId };
}

// ── 실시간 영상 ────────────────────────────────────────

/** 지금 켜면 끝나는 시각 (ms) */
function liveUntil(nowMs) {
  return nowMs + LIVE_MS;
}

/** 보호자 이름 (연결 문서의 guardianName). 없거나 이상하면 "보호자" */
function guardianName(name) {
  if (typeof name !== "string") return DEFAULT_GUARDIAN_NAME;
  const trimmed = name.trim();
  return trimmed ? trimmed.slice(0, MAX_NAME) : DEFAULT_GUARDIAN_NAME;
}

/** viewers의 바뀐 횟수 (없거나 이상하면 0) */
function revOf(viewers) {
  const rev = viewers && typeof viewers === "object" ? viewers[REV_KEY] : undefined;
  return typeof rev === "number" && Number.isFinite(rev) ? rev : 0;
}

/** 아직 보고 있는 보호자만 남긴다 ({보호자 uid: 끝나는 ms}, _rev는 빼고) */
function activeViewers(viewers, nowMs) {
  const out = {};
  if (!viewers || typeof viewers !== "object") return out;
  for (const [uid, until] of Object.entries(viewers)) {
    if (uid === REV_KEY) continue;
    if (typeof until === "number" && until > nowMs) out[uid] = until;
  }
  return out;
}

/** 보호자 하나가 켰을 때의 viewers (지난 보호자는 정리하고 _rev를 하나 올린다) */
function viewersAfterStart(viewers, guardianUid, nowMs) {
  return { ...activeViewers(viewers, nowMs), [guardianUid]: liveUntil(nowMs), [REV_KEY]: revOf(viewers) + 1 };
}

/** 보호자 하나가 껐을 때의 viewers (_rev를 하나 올린다) */
function viewersAfterStop(viewers, guardianUid, nowMs) {
  const out = activeViewers(viewers, nowMs);
  delete out[guardianUid];
  out[REV_KEY] = revOf(viewers) + 1;
  return out;
}

/** 가장 늦게 끝나는 보호자 {uid, until}. 없으면 null */
function latestViewer(viewers) {
  let best = null;
  for (const [uid, until] of Object.entries(viewers || {})) {
    if (uid === REV_KEY || typeof until !== "number") continue;
    if (best === null || until > best.until) best = { uid, until };
  }
  return best;
}

/**
 * 켠 뒤의 request: until = 보호자들 중 가장 늦은 값, by = 방금 켠 보호자 이름, rev = viewers._rev.
 * viewers는 트랜잭션으로 바꾼 뒤의 값이다.
 */
function requestAfterStart(viewers, by) {
  const latest = latestViewer(viewers);
  return { until: latest ? latest.until : 0, by: guardianName(by), rev: revOf(viewers) };
}

/**
 * 끈 뒤의 request. viewers는 트랜잭션으로 바꾼 뒤의 값이다 (여기서 rev를 다시 올리지 않는다).
 * - 남은 보호자가 없으면 {request: {until: 지금, by: null, rev}, nextViewer: null} → 차가 프레임을 멈추고 지운다
 * - 남았으면 until = 남은 보호자 중 가장 늦은 값, nextViewer = 그 보호자 uid (index.js가 이름을 찾아 by에 넣는다)
 */
function requestAfterStop(viewers, guardianUid, nowMs) {
  const rest = activeViewers(viewers, nowMs);
  delete rest[guardianUid];
  const rev = revOf(viewers);
  const latest = latestViewer(rest);
  if (!latest) return { viewers: rest, request: { until: nowMs, by: null, rev }, nextViewer: null };
  return { viewers: rest, request: { until: latest.until, by: null, rev }, nextViewer: latest.uid };
}

/**
 * request 트랜잭션: 지금 칸의 rev가 내 것보다 크면(더 나중에 바뀐 viewers로 이미 썼으면) 쓰지 않는다 (undefined).
 * 켜기·끄기가 겹쳐 request 쓰기 순서가 viewers 순서와 달라도, 마지막 viewers에 맞는 request가 남는다 (#258).
 * rev가 없는 옛 값은 -1로 본다.
 */
function requestUpdate(current, next) {
  const rev = current && typeof current === "object" && typeof current.rev === "number" ? current.rev : -1;
  return rev > next.rev ? undefined : next;
}

/** 켜기 트랜잭션 전 viewers에 보던 사람이 없었나 (그러면 지난 frame은 남은 장면이라 지운다) */
function nobodyWasWatching(viewersBefore, nowMs) {
  return Object.keys(activeViewers(viewersBefore, nowMs)).length === 0;
}

/**
 * 정리할 환자들 (cleanupLiveView). ends = liveEnds {환자 uid: 마지막 until}.
 * until이 지금보다 [graceMs] 넘게 지난 환자만 (보는 사람이 정말 없는지는 index.js가 viewers로 다시 본다).
 */
function endedPatients(ends, nowMs, graceMs = CLEANUP_GRACE_MS) {
  const out = [];
  if (!ends || typeof ends !== "object") return out;
  for (const [uid, until] of Object.entries(ends)) {
    if (!ID_PATTERN.test(uid)) continue;
    if (typeof until !== "number" || until + graceMs < nowMs) out.push(uid);
  }
  return out;
}

module.exports = {
  TOKEN_WINDOW_MS,
  LIVE_WINDOW_MS,
  LIVE_MS,
  VIDEO_SOURCES,
  CLOCK_SKEW_MS,
  MAX_FRAME_BYTES,
  MAX_CLIP_BYTES,
  CAR_SESSION_MS,
  CLEANUP_GRACE_MS,
  REV_KEY,
  DEFAULT_GUARDIAN_NAME,
  cleanId,
  cleanTokenRequest,
  cleanStartRequest,
  cleanStopRequest,
  toMillis,
  checkAlertForToken,
  checkAlertForLive,
  carUid,
  carClaims,
  liveUntil,
  guardianName,
  activeViewers,
  viewersAfterStart,
  viewersAfterStop,
  latestViewer,
  requestAfterStart,
  requestAfterStop,
  requestUpdate,
  revOf,
  nobodyWasWatching,
  endedPatients,
};
