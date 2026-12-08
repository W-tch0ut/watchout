/**
 * WatchOut 서버 함수 (Firebase Cloud Functions, Blaze 요금제로 배포됨). 이 파일은 연결만 한다.
 * 배포 방법: docs/mobile-guardian.md "푸시 알림 (#77)". 테스트: 이 폴더에서 `npm test`.
 *
 * - sendFallPush (#77): 응급 알림 문서가 생기면 연결된 보호자 폰들로 푸시
 * - petChat, transcribe (#113, #118): 펫 채팅 해석·음성 받아쓰기 (OpenAI)
 * - wakePatientForGuardianChat (#113): 보호자 질문이 오면 환자 폰 깨우기
 * Firebase 없이 도는 순수 로직은 각 파일(fallPush.js, petChat.js …)에 두고 테스트한다.
 *
 * 왜 서버가 보내나: 푸시를 보내려면 관리자 키가 필요하다. 이 키를 환자 폰 앱에 넣으면 앱을 뜯어서 훔칠 수 있다.
 * Cloud Functions는 Firebase 안에서 관리자 권한으로 돌기 때문에 키를 어디에도 둘 필요가 없다.
 */

const { onDocumentCreated } = require("firebase-functions/v2/firestore");
const { onCall, HttpsError } = require("firebase-functions/v2/https");
const { defineSecret } = require("firebase-functions/params");
const logger = require("firebase-functions/logger");
const { initializeApp } = require("firebase-admin/app");
const { getFirestore } = require("firebase-admin/firestore");
const { getMessaging } = require("firebase-admin/messaging");
const { buildMessages, deadTokens, failureCodes } = require("./fallPush");
const { cleanRequest, buildInput, parseReply, REPLY_SCHEMA } = require("./petChat");
const { cleanAudio, cleanText, HINT } = require("./transcribe");
const { buildWakeMessages } = require("./guardianChatWake");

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
    if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
    let req;
    try {
      req = cleanRequest(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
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
    if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
    let audio;
    try {
      audio = cleanAudio(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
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
