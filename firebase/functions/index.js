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
