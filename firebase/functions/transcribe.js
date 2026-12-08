/**
 * 음성 → 글자 (#113, #118) — 앱이 녹음한 짧은 말(m4a)을 받아 OpenAI 음성 인식으로 한국어 글자로 바꾼다.
 * 바꾼 글자는 앱이 펫 채팅(낱말 해석 → petChat)에 넣는다. 녹음은 저장하지 않고 로그에도 남기지 않는다.
 * 여기에는 검사 같은 순수 함수만 둔다 (실제 호출은 index.js의 transcribe, 테스트는 transcribe.test.js).
 */

// ── 설정 ──────────────────────────────────────────────

const MAX_AUDIO_BYTES = 1_000_000; // 약 1MB. 짧은 명령(15초 안쪽)이면 충분하다
const MIN_AUDIO_BYTES = 1_000; // 너무 짧으면(눌렀다 바로 뗌) 보내지 않는다

// 우리 앱에서 자주 쓰는 말. 음성 인식이 비슷한 다른 말로 잘못 듣지 않게 힌트로 준다
const HINT =
  "반려 로봇카 멍멍이에게 하는 짧은 한국어 명령. " +
  "예: 이리 와, 멈춰, 따라와, 왼쪽으로 돌아, 오른쪽으로 돌아, 앞으로 가, 뒤로 가, " +
  "휴대폰 가져다줘, 핸드폰, 약, 리모컨, 안경, 컵, 도와줘, 넘어졌어.";

// ── 검사·정리 ─────────────────────────────────────────

/** 앱이 보낸 값 검사: { audio: base64 문자열 } → Buffer. 틀리면 Error */
function cleanAudio(data) {
  const b64 = typeof data?.audio === "string" ? data.audio : "";
  if (!b64) throw new Error("audio is empty");
  // base64가 아닌 글자가 섞이면 거절 (Buffer.from은 조용히 버리므로 먼저 본다)
  if (!/^[A-Za-z0-9+/=\s]+$/.test(b64)) throw new Error("audio is not base64");
  const buf = Buffer.from(b64, "base64");
  if (buf.length < MIN_AUDIO_BYTES) throw new Error("audio is too short");
  if (buf.length > MAX_AUDIO_BYTES) throw new Error("audio is too long");
  return buf;
}

/** 음성 인식 결과 정리: 앞뒤 공백, 너무 긴 글자 자르기 */
function cleanText(text) {
  return (typeof text === "string" ? text : "").trim().slice(0, 200);
}

module.exports = { cleanAudio, cleanText, HINT, MAX_AUDIO_BYTES, MIN_AUDIO_BYTES };
