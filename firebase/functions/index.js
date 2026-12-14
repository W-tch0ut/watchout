/**
 * WatchOut 서버 함수 (Firebase Cloud Functions, Blaze 요금제로 배포됨). 이 파일은 연결만 한다.
 * 배포 방법: docs/mobile-guardian.md "푸시 알림 (#77)". 테스트: 이 폴더에서 `npm test`.
 *
 * - sendFallPush (#77): 응급 알림 문서가 생기면 연결된 보호자 폰들로 푸시
 * - petChat, transcribe (#113, #118): 펫 채팅 해석·음성 받아쓰기 (OpenAI)
 * - wakePatientForGuardianChat (#113): 보호자 질문이 오면 환자 폰 깨우기
 * - createInvite, redeemInvite (#217): 초대 코드 만들기·쓰기 (틀린 코드는 사용자마다 10분에 5번까지)
 * - carVideoToken, startLiveView, stopLiveView (#200): 보호자 응급 영상 (docs/guardian-video.md)
 * petChat·transcribe·createInvite·redeemInvite는 사용자(uid)마다 하루 횟수를 센다 (usage.js, #217).
 * Firebase 없이 도는 순수 로직은 각 파일(fallPush.js, petChat.js, invite.js, usage.js, video.js …)에 두고 테스트한다.
 *
 * 나중에 할 일 (#217): App Check(진짜 우리 앱에서 온 요청만 받기)는 콘솔 설정이 필요해 아직 켜지 않았다.
 * 켜면 onCall 옵션에 enforceAppCheck: true를 넣는다. 그 전까지는 로그인 + uid별 횟수로 막는다.
 *
 * 왜 서버가 보내나: 푸시를 보내려면 관리자 키가 필요하다. 이 키를 환자 폰 앱에 넣으면 앱을 뜯어서 훔칠 수 있다.
 * Cloud Functions는 Firebase 안에서 관리자 권한으로 돌기 때문에 키를 어디에도 둘 필요가 없다.
 */

const { onDocumentCreated } = require("firebase-functions/v2/firestore");
const { onCall, HttpsError } = require("firebase-functions/v2/https");
const { onSchedule } = require("firebase-functions/v2/scheduler");
const { defineSecret } = require("firebase-functions/params");
const logger = require("firebase-functions/logger");
const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");
const { getDatabase } = require("firebase-admin/database");
const { getFirestore, FieldValue } = require("firebase-admin/firestore");
const { getMessaging } = require("firebase-admin/messaging");
const { buildMessages, deadTokens, failureCodes } = require("./fallPush");
const { cleanRequest, buildInput, parseReply, REPLY_SCHEMA } = require("./petChat");
const { cleanAudio, cleanText, HINT } = require("./transcribe");
const { buildWakeMessages } = require("./guardianChatWake");
const invite = require("./invite");
const { nextUsage, LIMIT_MESSAGES } = require("./usage");
const video = require("./video");

initializeApp();

// ── 설정 ──────────────────────────────────────────────

// 모든 함수가 같은 리전(서울)에서 돈다. 앱 쪽 값(android/mobile/.../chat/CloudFunctions.kt)과 같아야 한다
const REGION = "asia-northeast3";

// API 키는 Secret Manager의 OPENAI_API_KEY에만 있다. 앱·코드·로그에는 없다.
const OPENAI_API_KEY = defineSecret("OPENAI_API_KEY");
// 짧은 해석이라 가볍고 싼 모델을 쓴다. 바꾸려면 여기를 고친다
const OPENAI_MODEL = "gpt-6-luna";
const TRANSCRIBE_MODEL = "gpt-transcribe";

// ── 공통 도우미 ───────────────────────────────────────

/**
 * 푸시를 보내고, 못 쓰게 된 토큰(앱을 지웠거나 로그아웃한 폰)은 지운다.
 * @param {object[]} messages FCM 메시지 (token 포함)
 * @param {(token: string) => import("firebase-admin/firestore").DocumentReference} tokenRef 토큰 문서 위치
 * @param {string} label 로그 이름 (개인정보 없이 숫자만 남긴다)
 */
async function sendAndPrune(messages, tokenRef, label) {
  const result = await getMessaging().sendEach(messages);
  // 실패 까닭은 오류 코드만 남긴다 (토큰·이름은 남기지 않음). 코드가 없으면 원인을 알 수 없었다
  const errors = failureCodes(result.responses);
  logger.info(`${label} sent`, { sent: result.successCount, failed: result.failureCount, errors });
  const dead = deadTokens(messages, result.responses);
  if (dead.length === 0) return;
  const batch = getFirestore().batch();
  dead.forEach((token) => batch.delete(tokenRef(token)));
  await batch.commit();
}

/** 로그인한 사용자 uid. 로그인하지 않았으면 거절 (onCall이 Firebase 로그인 토큰을 확인한다) */
function requireUid(request) {
  if (!request.auth?.uid) throw new HttpsError("unauthenticated", "로그인이 필요해요");
  return request.auth.uid;
}

/**
 * 오늘 [fn]을 한 번 더 써도 되면 1 올리고, 하루 한도를 넘었으면 resource-exhausted (#217).
 * usage/{uid}는 보안 규칙에 없어서 앱은 읽지도 쓰지도 못한다. 트랜잭션이라 동시에 불러도 정확히 센다.
 * 로그에는 함수 이름과 한도만 남긴다 (uid는 남기지 않는다).
 */
async function takeQuota(uid, fn) {
  const db = getFirestore();
  const ref = db.collection("usage").doc(uid);
  const r = await db.runTransaction(async (tx) => {
    const snap = await tx.get(ref);
    const next = nextUsage(snap.exists ? snap.data() : undefined, fn, Date.now());
    if (next.allowed) tx.set(ref, next.data); // 날이 바뀌었으면 지난 날 칸을 지우려고 통째로 쓴다
    return next;
  });
  if (!r.allowed) {
    logger.warn("daily limit reached", { fn, limit: r.limit });
    throw new HttpsError("resource-exhausted", LIMIT_MESSAGES[fn], { reason: "daily_limit" });
  }
}

/** OpenAI 연결 (키는 Secret Manager에서만 읽는다) */
function openai() {
  const OpenAI = require("openai");
  return { OpenAI, client: new OpenAI({ apiKey: OPENAI_API_KEY.value() }) };
}

// ── 응급 푸시 (#77) ───────────────────────────────────

exports.sendFallPush = onDocumentCreated(
  { document: "users/{patientUid}/alerts/{alertId}", region: REGION },
  async (event) => {
    const snap = event.data;
    if (!snap) return;
    const { patientUid, alertId } = event.params;
    const alert = snap.data();
    if (!alert || alert.kind !== "fall") return;

    const db = getFirestore();
    // 연결된 보호자: users/{환자}/links/{보호자 uid}
    const [links, patientProfile] = await Promise.all([
      db.collection("users").doc(patientUid).collection("links").get(),
      // 환자가 앱에서 정한 지금 이름 (앱 화면이 보여 주는 이름과 같다)
      db.collection("users").doc(patientUid).get(),
    ]);
    const guardians = await Promise.all(
      links.docs.map(async (link) => {
        const guardianUid = link.id;
        const [patientDoc, tokenDocs] = await Promise.all([
          // 보호자가 연결할 때 저장한 가족 이름 (보호자 화면과 같은 이름)
          db.collection("users").doc(guardianUid).collection("patients").doc(patientUid).get(),
          db.collection("users").doc(guardianUid).collection("pushTokens").get(),
        ]);
        return {
          uid: guardianUid,
          name: patientDoc.exists ? patientDoc.get("name") : undefined,
          tokens: tokenDocs.docs.map((d) => d.id),
        };
      }),
    );

    const patientName = patientProfile.exists ? patientProfile.get("name") : undefined;
    const messages = buildMessages({ patientUid, alertId, alert, patientName, guardians });
    // 개인정보(이름·연락처·토큰)는 로그에 남기지 않고 숫자만 남긴다
    if (messages.length === 0) {
      logger.info("fall push: no guardian tokens", { guardians: guardians.length });
      return;
    }
    // 토큰 → 그 토큰을 가진 보호자 (못 쓰는 토큰을 지울 위치)
    const ownerOf = new Map();
    guardians.forEach((g) => g.tokens.forEach((t) => ownerOf.set(t, g.uid)));
    await sendAndPrune(
      messages,
      (token) => db.collection("users").doc(ownerOf.get(token)).collection("pushTokens").doc(token),
      "fall push",
    );
  },
);

// ── 펫 채팅 (#113) ─────────────────────────────────────
// 앱이 못 알아들은 말을 OpenAI로 해석해 { reply, command }를 돌려준다.
// - 로그인한 사용자만 부를 수 있다 (onCall이 Firebase 로그인 토큰을 확인한다).
// - 사용자가 한 말은 로그에 남기지 않는다 (길이·명령 종류만).

exports.petChat = onCall(
  { region: REGION, secrets: [OPENAI_API_KEY], timeoutSeconds: 20, maxInstances: 3 },
  async (request) => {
    const uid = requireUid(request);
    let req;
    try {
      req = cleanRequest(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
    await takeQuota(uid, "petChat"); // 하루 300번 (#217)
    const { client } = openai();
    try {
      const response = await client.responses.create({
        model: OPENAI_MODEL,
        input: buildInput(req),
        max_output_tokens: 300,
        text: { format: { type: "json_schema", name: "pet_reply", schema: REPLY_SCHEMA, strict: true } },
      });
      const out = parseReply(response.output_text);
      logger.info("pet chat", { chars: req.text.length, cmd: out.command?.cmd ?? "none" });
      return out;
    } catch (e) {
      logger.error("pet chat failed", { status: e?.status, code: e?.code });
      throw new HttpsError("unavailable", "펫이 잠깐 대답을 못 해요. 다시 말해 주세요");
    }
  },
);

// ── 음성 → 글자 (#113, #118) ──────────────────────────
// 앱이 녹음한 짧은 말(m4a, base64)을 OpenAI 음성 인식(gpt-transcribe)으로 한국어 글자로 바꾼다.
// 녹음은 저장하지 않고, 로그에는 크기만 남긴다 (목소리·말한 내용은 남기지 않는다).

exports.transcribe = onCall(
  { region: REGION, secrets: [OPENAI_API_KEY], timeoutSeconds: 30, maxInstances: 3 },
  async (request) => {
    const uid = requireUid(request);
    let audio;
    try {
      audio = cleanAudio(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
    await takeQuota(uid, "transcribe"); // 하루 100번 (#217)
    const { OpenAI, client } = openai();
    try {
      const result = await client.audio.transcriptions.create({
        file: await OpenAI.toFile(audio, "voice.m4a", { type: "audio/mp4" }),
        model: TRANSCRIBE_MODEL,
        languages: ["ko"],
        prompt: HINT,
      });
      const text = cleanText(result.text);
      logger.info("transcribe", { bytes: audio.length, chars: text.length });
      return { text };
    } catch (e) {
      logger.error("transcribe failed", { status: e?.status, code: e?.code });
      throw new HttpsError("unavailable", "잘 못 들었어요. 다시 말해 주세요");
    }
  },
);

// ── 보호자 질문 → 환자 폰 깨우기 (#113) ─────────────────
// 보호자가 채팅으로 가족 상태를 물으면 환자 폰에 data 푸시를 보내, 앱이 꺼져 있어도 답을 쓰게 한다.

exports.wakePatientForGuardianChat = onDocumentCreated(
  { document: "users/{patientUid}/guardianChats/{chatId}", region: REGION },
  async (event) => {
    const { patientUid, chatId } = event.params;
    const tokensCol = getFirestore().collection("users").doc(patientUid).collection("pushTokens");
    const tokens = await tokensCol.get();
    const messages = buildWakeMessages({ patientUid, chatId, tokens: tokens.docs.map((d) => d.id) });
    if (messages.length === 0) {
      logger.info("guardian chat wake: no patient tokens");
      return;
    }
    await sendAndPrune(messages, (token) => tokensCol.doc(token), "guardian chat wake");
  },
);

// ── 환자 ↔ 보호자 초대 코드 (#50, #138, #217) ─────────────
// 전에는 폰이 invites/{코드}를 직접 읽고 연결 문서를 썼다. 그러면 로그인한 누구나 코드를 하나씩 맞혀 볼 수 있어서
// 만들기·쓰기를 모두 서버로 옮기고, 보안 규칙에서 폰의 invites 읽기·만들기와 links·patients 만들기를 닫았다.
// 문서 위치와 필드는 전과 같다 (보호자 화면·응급 알림 규칙·푸시가 그대로 돈다).
// 로그에는 코드·이름·uid를 남기지 않는다 (결과 종류만).

/** 서버 시각(Timestamp) → ms. 없으면 undefined (만료로 본다) */
const toMillis = (ts) => (typeof ts?.toMillis === "function" ? ts.toMillis() : undefined);

// 환자: { guardianId, patientName } → { code }. 내 보호자 연락처 앞으로만 만들 수 있다
exports.createInvite = onCall({ region: REGION, timeoutSeconds: 20, maxInstances: 3 }, async (request) => {
  const uid = requireUid(request);
  let req;
  try {
    req = invite.cleanCreateRequest(request.data);
  } catch (e) {
    throw new HttpsError("invalid-argument", e.message);
  }
  const db = getFirestore();
  const guardian = await db.collection("users").doc(uid).collection("guardians").doc(req.guardianId).get();
  if (!guardian.exists) throw new HttpsError("not-found", "보호자 연락처를 찾지 못했어요", { reason: "no_guardian" });
  await takeQuota(uid, "createInvite");

  // 만료된 코드와 같은 보호자에게 전에 만든 코드는 지운다 (#78, #138)
  const invites = db.collection("invites");
  const mine = await invites.where("patientUid", "==", uid).get();
  const stale = invite.staleInvites(
    mine.docs.map((d) => ({ code: d.id, guardianId: d.get("guardianId"), createdAtMs: toMillis(d.get("createdAt")) })),
    req.guardianId,
    Date.now(),
  );
  if (stale.length > 0) {
    const batch = db.batch();
    stale.forEach((code) => batch.delete(invites.doc(code)));
    await batch.commit();
  }

  // 6자리라 다른 환자의 코드와 겹칠 수 있다 → create()는 이미 있으면 실패하니 새 코드로 다시
  for (let i = 0; i < invite.CREATE_TRIES; i++) {
    const code = invite.generateCode();
    try {
      await invites.doc(code).create({
        patientUid: uid,
        patientName: req.patientName,
        guardianId: req.guardianId,
        createdAt: FieldValue.serverTimestamp(),
      });
      logger.info("invite created", { tries: i + 1, cleaned: stale.length });
      return { code };
    } catch (e) {
      if (e?.code === 6 || e?.code === "already-exists") continue; // gRPC ALREADY_EXISTS
      logger.error("invite create failed", { code: e?.code });
      throw new HttpsError("unavailable", "초대 코드를 만들지 못했어요. 다시 시도해 주세요");
    }
  }
  throw new HttpsError("unavailable", "초대 코드를 만들지 못했어요. 다시 시도해 주세요");
});

// 보호자: { code, guardianName } → { patientUid, patientName }.
// 한 트랜잭션에서: 막혀 있나 → 코드 검사 → (틀리면 inviteAttempts/{uid}에 세기) / (맞으면 연결 두 문서 쓰고 코드 지우기)
exports.redeemInvite = onCall({ region: REGION, timeoutSeconds: 20, maxInstances: 3 }, async (request) => {
  const uid = requireUid(request);
  let req;
  try {
    req = invite.cleanRedeemRequest(request.data);
  } catch (e) {
    throw new HttpsError("invalid-argument", e.message);
  }
  await takeQuota(uid, "redeemInvite");

  const db = getFirestore();
  // 틀린 시도 기록: 앱은 못 읽고 못 쓴다 (보안 규칙에 없음)
  const attemptsRef = db.collection("inviteAttempts").doc(uid);
  const inviteRef = db.collection("invites").doc(req.code);
  const result = await db.runTransaction(async (tx) => {
    const now = Date.now();
    const [attemptsSnap, inviteSnap] = await Promise.all([tx.get(attemptsRef), tx.get(inviteRef)]);
    const attempts = attemptsSnap.exists ? attemptsSnap.data() : null;
    // 막혀 있으면 맞는 코드라도 받지 않는다 (아니면 막힌 동안에도 계속 맞혀 볼 수 있다)
    if (invite.isLocked(attempts, now)) return { reason: invite.REASON.tooMany };

    const data = inviteSnap.exists ? inviteSnap.data() : null;
    const inv = data && { ...data, createdAtMs: toMillis(data.createdAt) };
    const reason = invite.checkInvite(inv, uid, now);
    if (reason) {
      if (invite.countsAsFailure(reason)) tx.set(attemptsRef, invite.recordFailure(attempts, now));
      if (reason === invite.REASON.expired) tx.delete(inviteRef); // 지난 코드는 정리
      return { reason };
    }
    const docs = invite.buildLinkDocs({
      invite: inv,
      code: req.code,
      guardianName: req.guardianName,
      serverTime: FieldValue.serverTimestamp(),
    });
    tx.set(db.collection("users").doc(inv.patientUid).collection("links").doc(uid), docs.link);
    tx.set(db.collection("users").doc(uid).collection("patients").doc(inv.patientUid), docs.patient);
    tx.delete(inviteRef); // 한 번 쓴 코드는 바로 지운다 (#138)
    return { patientUid: inv.patientUid, patientName: docs.patient.name };
  });

  if (result.reason) {
    logger.info("invite redeem refused", { reason: result.reason });
    const err = invite.REDEEM_ERRORS[result.reason];
    throw new HttpsError(err.code, err.message, { reason: result.reason });
  }
  logger.info("invite redeemed");
  return result;
});

// ── 보호자 응급 영상 (#200) ────────────────────────────
// 흐름·값은 docs/guardian-video.md, 판단은 video.js. 로그에는 uid·이름·토큰을 남기지 않는다.

/** 요청 값 검사. 틀리면 invalid-argument */
function cleanOr400(clean, data) {
  try {
    return clean(data);
  } catch (e) {
    throw new HttpsError("invalid-argument", e.message);
  }
}

/** video.js의 {code, message} → HttpsError */
function throwIf(problem) {
  if (problem) throw new HttpsError(problem.code, problem.message);
}

/** 연결 문서 users/{환자}/links/{보호자}. 없으면 permission-denied */
async function linkOf(patientUid, guardianUid) {
  const link = await getFirestore().collection("users").doc(patientUid).collection("links").doc(guardianUid).get();
  if (!link.exists) throw new HttpsError("permission-denied", "연결된 보호자만 볼 수 있어요");
  return link;
}

function alertRef(patientUid, alertId) {
  return getFirestore().collection("users").doc(patientUid).collection("alerts").doc(alertId);
}

// 환자 폰이 부른다: 차가 그 환자·그 알림 칸에만 쓸 수 있는 토큰 (1시간 안에 차가 로그인해야 한다).
// 로그인한 뒤 규칙이 받는 것은 24시간까지(auth_time), 새 토큰을 주면 앞 토큰의 새로 고침은 끊긴다 (#258).
// 알림은 부른 사람의 칸(users/{나}/alerts)에서만 찾으므로 환자 본인만 받을 수 있다.
// 서명에는 함수 서비스 계정의 "서비스 계정 토큰 생성자" 권한이 필요하다 (docs/guardian-video.md 배포 3).
exports.carVideoToken = onCall({ region: REGION, timeoutSeconds: 10, maxInstances: 3 }, async (request) => {
  if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
  const { alertId } = cleanOr400(video.cleanTokenRequest, request.data);
  const patientUid = request.auth.uid;
  const snap = await alertRef(patientUid, alertId).get();
  const now = Date.now();
  throwIf(video.checkAlertForToken(snap.exists ? snap.data() : null, now));
  const carUid = video.carUid(patientUid);
  // 앞 알림 때 차가 받은 새로 고침 토큰을 끊는다 (#258). 사용자 지정 토큰으로 받은 새로 고침 토큰은 기한이 없어서,
  // 끊지 않으면 MQTT에서 훔친 옛 토큰으로 계속 ID 토큰을 받을 수 있다. 이미 받은 ID 토큰은 1시간 안에 끝나고,
  // 규칙도 로그인(auth_time) 뒤 24시간까지만 받는다 (database.rules.json·storage.rules).
  await getAuth()
    .revokeRefreshTokens(carUid)
    .catch((e) => {
      if (e?.code !== "auth/user-not-found") throw e; // 처음이면 아직 차 사용자가 없다
    });
  const token = await getAuth().createCustomToken(carUid, video.carClaims(patientUid, alertId));
  logger.info("car video token");
  return { token, expiresAt: now + 3600 * 1000 };
});

/** request를 rev가 더 크거나 같을 때만 쓴다 (video.requestUpdate, #258) */
async function writeRequest(live, next) {
  await live.child("request").transaction((current) => video.requestUpdate(current, next));
}

/** 보는 사람이 없을 때 남은 실시간 칸을 지운다: 장면(frame)과 조이스틱(drive) */
async function clearLive(live) {
  await Promise.all([live.child("frame").remove(), live.child("drive").remove()]);
}

// 보호자 폰이 부른다: 실시간 영상 3분 켜기 → {until}
// Realtime Database 주소는 함수 환경(FIREBASE_CONFIG)의 기본 인스턴스를 쓴다.
exports.startLiveView = onCall({ region: REGION, timeoutSeconds: 10, maxInstances: 3 }, async (request) => {
  if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
  const { patientUid, alertId } = cleanOr400(video.cleanStartRequest, request.data);
  const guardianUid = request.auth.uid;
  const [link, snap] = await Promise.all([linkOf(patientUid, guardianUid), alertRef(patientUid, alertId).get()]);
  const now = Date.now();
  throwIf(video.checkAlertForLive(snap.exists ? snap.data() : null, now));

  const live = getDatabase().ref(`live/${patientUid}`);
  // viewers만 묶어 바꾼다 (frame은 1초에 5번 바뀌어 같이 묶으면 계속 다시 하게 된다).
  // viewers._rev를 올리고 request에도 같은 rev를 넣어, 끄기와 겹쳐 순서가 바뀌어도 옛 request가 덮지 않게 한다 (#258).
  let before = null;
  const result = await live.child("viewers").transaction((viewers) => {
    before = viewers; // 마지막으로 불린 것이 실제로 쓴 바로 앞 값
    return video.viewersAfterStart(viewers, guardianUid, now);
  });
  const viewers = result.snapshot.val() || {};
  // 아무도 안 보던 중이면 frame에 남은 지난 장면(차가 꺼져 못 지운 것)을 먼저 지운다 (#258)
  if (video.nobodyWasWatching(before, now)) await live.child("frame").remove();
  const next = video.requestAfterStart(viewers, link.get("guardianName"));
  await writeRequest(live, next);
  await getDatabase()
    .ref(`liveEnds/${patientUid}`)
    .transaction((until) => Math.max(typeof until === "number" ? until : 0, next.until));
  logger.info("live view start", { viewers: Object.keys(video.activeViewers(viewers, now)).length });
  return { until: viewers[guardianUid] ?? video.liveUntil(now) };
});

// 보호자 폰이 부른다: 내 실시간 영상 끄기. 남은 보호자가 없으면 request.until = 지금 → 차가 멈추고 프레임을 지운다
exports.stopLiveView = onCall({ region: REGION, timeoutSeconds: 10, maxInstances: 3 }, async (request) => {
  if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
  const { patientUid } = cleanOr400(video.cleanStopRequest, request.data);
  const guardianUid = request.auth.uid;
  await linkOf(patientUid, guardianUid);
  const now = Date.now();

  const live = getDatabase().ref(`live/${patientUid}`);
  const result = await live.child("viewers").transaction((viewers) => video.viewersAfterStop(viewers, guardianUid, now));
  const { request: next, nextViewer } = video.requestAfterStop(result.snapshot.val() || {}, guardianUid, now);
  if (nextViewer) {
    const other = await getFirestore().collection("users").doc(patientUid).collection("links").doc(nextViewer).get();
    next.by = video.guardianName(other.exists ? other.get("guardianName") : undefined);
  }
  await writeRequest(live, next);
  // 보는 보호자가 아무도 없으면 장면·조이스틱 칸도 지운다 (#205·#258. 차도 지우지만 차가 꺼져 있을 수 있다)
  if (!nextViewer) await clearLive(live);
  logger.info("live view stop", { others: nextViewer ? 1 : 0 });
  return { until: next.until };
});

// 10분마다: 3분이 끝났는데 아무도 끄지 않은(화면을 닫지 못한 채 폰이 꺼짐 등) 실시간 영상의 장면·조이스틱 칸을 지운다 (#258).
// 차가 켜져 있으면 차가 먼저 지우지만, 차가 꺼지거나 끊기면 마지막 장면이 서버에 남는다.
// liveEnds/{환자} = 마지막으로 켠 영상의 끝 시각(서버만 씀). 모든 live를 읽지 않으려고(장면이 커서) 이 목록만 본다.
exports.cleanupLiveView = onSchedule({ region: REGION, schedule: "every 10 minutes", timeoutSeconds: 60 }, async () => {
  const db = getDatabase();
  const now = Date.now();
  const ends = (await db.ref("liveEnds").get()).val();
  let cleared = 0;
  for (const patientUid of video.endedPatients(ends, now)) {
    const live = db.ref(`live/${patientUid}`);
    const viewers = (await live.child("viewers").get()).val();
    if (!video.nobodyWasWatching(viewers, now)) continue; // 그새 다시 켰다 (다음에 다시 봄)
    await clearLive(live);
    await db.ref(`liveEnds/${patientUid}`).transaction((until) =>
      typeof until === "number" && until > now ? until : null,
    );
    cleared += 1;
  }
  logger.info("live view cleanup", { cleared });
});
