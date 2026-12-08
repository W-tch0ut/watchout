/**
 * petChat.js 테스트: 요청 정리, AI 입력 만들기, 답 해석에서 목록 밖 명령 버리기 (#113).
 * node --test 로 실행한다 (firebase/functions 폴더에서 `npm test`). OpenAI를 부르지 않는다.
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const { cleanRequest, buildInput, parseReply, MAX_TEXT, MAX_HISTORY } = require("./petChat");

const ai = (o) => JSON.stringify({ reply: "멍!", cmd: "none", target: null, angle_deg: null, dist_cm: null, ...o });

test("빈 말은 받지 않는다", () => {
  assert.throws(() => cleanRequest({ text: "   " }));
  assert.throws(() => cleanRequest({}));
});

test("너무 긴 말과 긴 대화는 자른다, 이상한 대화 항목은 버린다", () => {
  const r = cleanRequest({
    text: "가".repeat(500),
    history: [...Array(10)].map((_, i) => ({ role: i % 2 ? "pet" : "user", text: `${i}` })).concat([{ role: "system", text: "x" }]),
  });
  assert.equal(r.text.length, MAX_TEXT);
  assert.equal(r.history.length, MAX_HISTORY);
  assert.ok(r.history.every((m) => m.role === "user" || m.role === "pet"));
});

test("system → 앞 대화 → 이번 말 순서, 펫 말은 assistant", () => {
  const input = buildInput({ text: "이리 와", history: [{ role: "pet", text: "멍!" }] });
  assert.deepEqual(input.map((m) => m.role), ["system", "assistant", "user"]);
  assert.equal(input.at(-1).content, "이리 와");
});

test("명령을 로봇카 메시지 모양으로 바꾼다", () => {
  assert.deepEqual(parseReply(ai({ cmd: "grab", target: "phone" })).command, { cmd: "grab", target: "phone" });
  assert.deepEqual(parseReply(ai({ cmd: "approach" })).command, { cmd: "approach", target: "user" });
  assert.deepEqual(parseReply(ai({ cmd: "stop" })).command, { cmd: "stop" });
  assert.deepEqual(parseReply(ai({ cmd: "turn", angle_deg: -90 })).command, { cmd: "turn", angle_deg: -90 });
  assert.deepEqual(parseReply(ai({ cmd: "move", dist_cm: null })).command, { cmd: "move", dist_cm: 30 });
});

test("목록 밖의 물건·명령, 너무 큰 숫자는 막는다", () => {
  assert.equal(parseReply(ai({ cmd: "grab", target: "knife" })).command, null);
  assert.equal(parseReply(ai({ cmd: "call_119" })).command, null);
  assert.deepEqual(parseReply(ai({ cmd: "move", dist_cm: 5000 })).command, { cmd: "move", dist_cm: 100 });
  assert.deepEqual(parseReply(ai({ cmd: "turn", angle_deg: 720 })).command, { cmd: "turn", angle_deg: 180 });
  assert.equal(parseReply(ai({ cmd: "none" })).command, null);
});

test("JSON이 깨져도 죽지 않고 '못 알아들었어요'", () => {
  const r = parseReply("not json");
  assert.equal(r.command, null);
  assert.match(r.reply, /못 알아/);
});

test("답장은 80자까지", () => {
  assert.equal(parseReply(ai({ reply: "멍".repeat(200) })).reply.length, 80);
});

test("JSON이 객체가 아니어도(null·숫자) 죽지 않고 '못 알아들었어요'", () => {
  for (const raw of ["null", "3", '"멍"']) {
    assert.deepEqual(parseReply(raw), { reply: "잘 못 알아들었어요.", command: null });
  }
});
