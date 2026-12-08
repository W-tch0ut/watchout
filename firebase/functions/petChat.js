/**
 * 펫 채팅 (#113) — 사용자가 한 말(글자)을 로봇카 명령 + 펫의 짧은 답장으로 바꾼다.
 *
 * 폰 앱이 먼저 정해진 낱말 해석기(VoiceCommandParser)로 알아들어 보고, 못 알아들은 말만 여기로 보낸다.
 * AI가 무엇을 답하든 **정해진 명령 목록 밖의 것은 받지 않는다** (아래 parseReply에서 한 번, 폰에서 또 한 번 검사).
 * 안드로이드·OpenAI 없이 테스트할 수 있게 순수 함수만 둔다. 실제 호출은 index.js의 petChat, 테스트는 petChat.test.js.
 */

// ── 설정 (받는 길이·명령 목록) ─────────────────────────

const MAX_TEXT = 200; // 한 번에 받는 글자 수
const MAX_HISTORY = 6; // 앞 대화는 이만큼만 보낸다 (비용·개인정보 줄이기)
const MAX_REPLY = 80;

const COMMANDS = ["none", "stop", "approach", "follow", "turn", "move", "grab"];
const GRAB_TARGETS = ["phone", "medicine", "remote", "glasses", "cup"];
const MAX_ANGLE = 180;
const MAX_DIST_CM = 100;

// ── AI에게 주는 지시와 답 모양 ────────────────────────

const SYSTEM_PROMPT = `너는 환자 곁을 지키는 반려 로봇카 "멍멍이"야. 사용자는 집에 있는 노인 또는 환자야.
사용자가 한 말을 보고 (1) 로봇카가 할 명령 하나와 (2) 짧은 한국어 답장을 정해.

명령 (cmd) — 하나만 고른다:
- "stop": 멈춰, 그만, 가만히 있어. 위험하거나 그만하라는 말이면 항상 stop.
- "approach": 이리 와, 나한테 와, 도와줘, 넘어졌어 등 사용자에게 다가와야 할 때. target은 null.
- "follow": 따라와.
- "turn": 돌기. angle_deg: 왼쪽은 양수(90), 오른쪽은 음수(-90), 뒤돌기는 180.
- "move": 앞뒤 이동. dist_cm: 앞은 양수, 뒤는 음수. 말이 없으면 30.
- "grab": 물건 가져오기. target은 phone(휴대폰), medicine(약), remote(리모컨), glasses(안경), cup(컵) 중 하나.
  목록에 없는 물건이면 cmd는 "none"으로 하고 그 물건은 아직 못 가져온다고 답한다.
- "none": 명령이 아닌 말(인사, 잡담, 질문).
안 쓰는 값(target, angle_deg, dist_cm)은 null.

답장 (reply):
- 다정하고 짧은 존댓말로 40자 안쪽. "멍!" 같은 소리와 이모지는 붙이지 않는다. 예: "지금 갈게요."
- 병명·진단·약 복용 방법은 말하지 않는다. 몸이 많이 아프다고 하면 다가가면서 가족이나 119에 연락하라고 권한다.
- 너는 119에 직접 연락하지 못한다. 연락했다고 말하지 않는다.`;

// OpenAI Structured Outputs(strict) 스키마: 모든 칸이 required, 안 쓰는 값은 null
const REPLY_SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["reply", "cmd", "target", "angle_deg", "dist_cm"],
  properties: {
    reply: { type: "string" },
    cmd: { type: "string", enum: COMMANDS },
    target: { type: ["string", "null"], enum: [...GRAB_TARGETS, null] },
    angle_deg: { type: ["integer", "null"] },
    dist_cm: { type: ["integer", "null"] },
  },
};

// ── 요청 정리 ─────────────────────────────────────────

/** 앱이 보낸 값을 검사하고 정리한다. 틀리면 Error (index.js가 invalid-argument로 바꾼다) */
function cleanRequest(data) {
  const text = typeof data?.text === "string" ? data.text.trim() : "";
  if (!text) throw new Error("text is empty");
  const history = Array.isArray(data?.history) ? data.history : [];
  return {
    text: text.slice(0, MAX_TEXT),
    history: history
      .filter((m) => m && (m.role === "user" || m.role === "pet") && typeof m.text === "string")
      .slice(-MAX_HISTORY)
      .map((m) => ({ role: m.role, text: m.text.slice(0, MAX_TEXT) })),
  };
}

/** OpenAI Responses API의 input (system + 앞 대화 + 이번 말) */
function buildInput({ text, history }) {
  return [
    { role: "system", content: SYSTEM_PROMPT },
    ...history.map((m) => ({ role: m.role === "pet" ? "assistant" : "user", content: m.text })),
    { role: "user", content: text },
  ];
}

// ── 답 해석 (목록 밖은 버린다) ─────────────────────────

const clamp = (v, max) => Math.max(-max, Math.min(max, Math.round(v)));

/**
 * AI가 돌려준 JSON 글자 → 앱에 보낼 { reply, command }.
 * command는 로봇카 메시지 모양({"cmd":"grab","target":"phone"} 등)이거나 null.
 * 목록 밖의 명령·물건·이상한 숫자는 버린다 (명령 없이 답장만).
 */
function parseReply(outputText) {
  let o;
  try {
    o = JSON.parse(outputText);
  } catch {
    return { reply: "잘 못 알아들었어요.", command: null };
  }
  // JSON이지만 객체가 아니면(null, 숫자 …) 알아듣지 못한 것으로 본다
  if (!o || typeof o !== "object") return { reply: "잘 못 알아들었어요.", command: null };
  const reply = (typeof o.reply === "string" && o.reply.trim()) || "네.";
  const out = { reply: reply.trim().slice(0, MAX_REPLY), command: null };
  switch (o.cmd) {
    case "stop":
      out.command = { cmd: "stop" };
      break;
    case "approach":
    case "follow":
      out.command = { cmd: o.cmd, target: "user" };
      break;
    case "turn":
      if (Number.isFinite(o.angle_deg) && o.angle_deg !== 0) out.command = { cmd: "turn", angle_deg: clamp(o.angle_deg, MAX_ANGLE) };
      break;
    case "move": {
      const d = Number.isFinite(o.dist_cm) && o.dist_cm !== 0 ? o.dist_cm : 30;
      out.command = { cmd: "move", dist_cm: clamp(d, MAX_DIST_CM) };
      break;
    }
    case "grab":
      if (GRAB_TARGETS.includes(o.target)) out.command = { cmd: "grab", target: o.target };
      break;
    default:
      break;
  }
  return out;
}

module.exports = {
  cleanRequest,
  buildInput,
  parseReply,
  REPLY_SCHEMA,
  SYSTEM_PROMPT,
  COMMANDS,
  GRAB_TARGETS,
  MAX_TEXT,
  MAX_HISTORY,
};
