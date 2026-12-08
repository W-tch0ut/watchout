/**
 * transcribe.js 테스트: 녹음 검사(base64·길이)와 받아쓴 글자 정리 (#113).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). OpenAI를 부르지 않는다. 가짜 바이트만 쓴다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const { cleanAudio, cleanText, MAX_AUDIO_BYTES, MIN_AUDIO_BYTES } = require("./transcribe");

const b64 = (n) => Buffer.alloc(n, 7).toString("base64");

test("정상 길이의 base64 녹음은 Buffer로 바꾼다", () => {
  const buf = cleanAudio({ audio: b64(5000) });
  assert.equal(buf.length, 5000);
});

test("비었거나, 너무 짧거나, 너무 길면 거절한다", () => {
  assert.throws(() => cleanAudio({}));
  assert.throws(() => cleanAudio({ audio: "" }));
  assert.throws(() => cleanAudio({ audio: b64(MIN_AUDIO_BYTES - 1) }), /short/);
  assert.throws(() => cleanAudio({ audio: b64(MAX_AUDIO_BYTES + 1) }), /long/);
});

test("base64가 아니면 거절한다", () => {
  assert.throws(() => cleanAudio({ audio: "이건 녹음이 아님!" }), /base64/);
});

test("인식 결과는 공백을 정리하고 200자로 자른다", () => {
  assert.equal(cleanText("  이리 와  "), "이리 와");
  assert.equal(cleanText("가".repeat(500)).length, 200);
  assert.equal(cleanText(undefined), "");
});
