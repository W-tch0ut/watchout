// 가족 응급 푸시 보내기 (#77) — Firebase Cloud Functions
//
// 응급 알림 문서(users/{환자}/alerts/{id})가 새로 생기면, 그 환자와 연결된 보호자 폰들로 푸시를 보낸다.
// 앱이 꺼져 있거나 폰이 잠겨 있어도 보호자 폰 알림창에 뜬다 (UC4: 1분 안에 가족이 알기).
//
// ⚠️ Cloud Functions는 Blaze(종량제) 요금제에서만 배포할 수 있다. 지금 프로젝트는 무료(Spark)라서
//    코드만 준비해 두고 배포하지 않았다. 배포 방법: docs/mobile-guardian.md "푸시 알림 (#77)".
//
// 왜 서버가 보내나: 푸시를 보내려면 관리자 키가 필요하다. 이 키를 환자 폰 앱에 넣으면 앱을 뜯어서 훔칠 수 있다.
// Cloud Functions는 Firebase 안에서 관리자 권한으로 돌기 때문에 키를 어디에도 둘 필요가 없다.

const { onDocumentCreated } = require("firebase-functions/v2/firestore");
const logger = require("firebase-functions/logger");
const { initializeApp } = require("firebase-admin/app");
const { getFirestore } = require("firebase-admin/firestore");
const { getMessaging } = require("firebase-admin/messaging");
const { buildMessages, deadTokens } = require("./fallPush");

initializeApp();

exports.sendFallPush = onDocumentCreated(
  { document: "users/{patientUid}/alerts/{alertId}", region: "asia-northeast3" },
  async (event) => {
    const snap = event.data;
    if (!snap) return;
    const { patientUid, alertId } = event.params;
    const alert = snap.data();
    if (!alert || alert.kind !== "fall") return;

    const db = getFirestore();
    // 연결된 보호자: users/{환자}/links/{보호자 uid}
    const links = await db.collection("users").doc(patientUid).collection("links").get();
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

    const messages = buildMessages({ patientUid, alertId, alert, guardians });
    // 개인정보(이름·연락처·토큰)는 로그에 남기지 않고 숫자만 남긴다
    if (messages.length === 0) {
      logger.info("fall push: no guardian tokens", { guardians: guardians.length });
      return;
    }
    const result = await getMessaging().sendEach(messages);
    logger.info("fall push sent", { sent: result.successCount, failed: result.failureCount });

    // 못 쓰는 토큰 정리
    const dead = new Set(deadTokens(messages, result.responses));
    if (dead.size === 0) return;
    const batch = db.batch();
    for (const g of guardians) {
      for (const token of g.tokens) {
        if (dead.has(token)) batch.delete(db.collection("users").doc(g.uid).collection("pushTokens").doc(token));
      }
    }
    await batch.commit();
  },
);

// ── 펫 채팅 (#113) ─────────────────────────────────────
// 앱이 못 알아들은 말을 OpenAI로 해석해 { reply, command }를 돌려준다.
// - 로그인한 사용자만 부를 수 있다 (onCall이 Firebase 로그인 토큰을 확인한다).
// - API 키는 Secret Manager의 OPENAI_API_KEY에만 있다. 앱·코드·로그에는 없다.
// - 사용자가 한 말은 로그에 남기지 않는다 (길이·명령 종류만).
const { onCall, HttpsError } = require("firebase-functions/v2/https");
const { defineSecret } = require("firebase-functions/params");
const { cleanRequest, buildInput, parseReply, REPLY_SCHEMA } = require("./petChat");

const OPENAI_API_KEY = defineSecret("OPENAI_API_KEY");
// 짧은 해석이라 가볍고 싼 모델을 쓴다. 바꾸려면 여기를 고친다
const OPENAI_MODEL = "gpt-6-luna";

exports.petChat = onCall(
  { region: "asia-northeast3", secrets: [OPENAI_API_KEY], timeoutSeconds: 20, maxInstances: 3 },
  async (request) => {
    if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
    let req;
    try {
      req = cleanRequest(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
    const OpenAI = require("openai");
    const client = new OpenAI({ apiKey: OPENAI_API_KEY.value() });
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

// ── 음성 → 글자 (#113) ─────────────────────────────────
// 앱이 녹음한 짧은 말(m4a, base64)을 OpenAI 음성 인식(gpt-transcribe)으로 한국어 글자로 바꾼다.
// 녹음은 저장하지 않고, 로그에는 크기만 남긴다 (목소리·말한 내용은 남기지 않는다).
const { cleanAudio, cleanText, HINT } = require("./transcribe");
const TRANSCRIBE_MODEL = "gpt-transcribe";

exports.transcribe = onCall(
  { region: "asia-northeast3", secrets: [OPENAI_API_KEY], timeoutSeconds: 30, maxInstances: 3 },
  async (request) => {
    if (!request.auth) throw new HttpsError("unauthenticated", "로그인이 필요해요");
    let audio;
    try {
      audio = cleanAudio(request.data);
    } catch (e) {
      throw new HttpsError("invalid-argument", e.message);
    }
    const OpenAI = require("openai");
    const client = new OpenAI({ apiKey: OPENAI_API_KEY.value() });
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
const { buildWakeMessages } = require("./guardianChatWake");

exports.wakePatientForGuardianChat = onDocumentCreated(
  { document: "users/{patientUid}/guardianChats/{chatId}", region: "asia-northeast3" },
  async (event) => {
    const { patientUid, chatId } = event.params;
    const tokens = await getFirestore().collection("users").doc(patientUid).collection("pushTokens").get();
    const messages = buildWakeMessages({ patientUid, chatId, tokens: tokens.docs.map((d) => d.id) });
    if (messages.length === 0) {
      logger.info("guardian chat wake: no patient tokens");
      return;
    }
    const result = await getMessaging().sendEach(messages);
    logger.info("guardian chat wake sent", { sent: result.successCount, failed: result.failureCount });
  },
);
