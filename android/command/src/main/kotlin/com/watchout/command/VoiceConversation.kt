// 버튼을 누르고 말하는 한 번 한 번을 잇는 대화 상태 (#69, #138).
// 중간 받아쓰기에서 멈춤은 한 번만 보내기, "어떤 물건?" 뒤 1분 안의 짧은 대답만 물건으로 받기.
// 워치 음성(VoiceViewModel)과 펫 채팅(ChatEngine)이 같이 쓴다.
package com.watchout.command

/**
 * 버튼을 누르고 말하는 "한 번 한 번"을 이어서 다루는 대화 상태.
 *
 * [VoiceCommandParser]는 한 문장만 보는 순수 함수라 앞뒤 사정을 모른다. 여기서 두 가지를 기억한다.
 *
 * 1. **멈춤은 한 번만**: 말하는 도중(partial)에 "멈춰"가 들리면 바로 stop을 보낸다.
 *    그 뒤 문장이 끝나서(final) 같은 "멈춰"가 또 오면 두 번 보내지 않는다.
 * 2. **"어떤 물건?" 다음 대답**: "가져다줘"만 듣고 물건을 물었다면, 다음 한 마디가 **짧은 대답**
 *    ("휴대폰", "약이요", "안경 좀 줘")일 때만 grab으로 알아듣는다 ([VoiceCommandParser.answerTarget]).
 *    - 한 번 묻고 나면 잊는다(계속 기다리지 않는다).
 *    - [ANSWER_WINDOW_MS]가 지나서 한 말은 대답으로 보지 않는다 (#138: 한참 뒤 "내일 약속…"이 약 가져오기가 되지 않게).
 *    - 대답이 아닌 말은 보통 문장으로 해석한다. 채팅은 그래도 모르면 AI가 앞 대화(질문 포함)를 보고 판단한다.
 *
 * 안드로이드에 의존하지 않아서 JUnit으로 시나리오를 그대로 시험할 수 있다.
 * 사용 순서: [startTurn] → [onPartial] 여러 번 → [onFinal] 한 번.
 *
 * @param now 지금 시각(ms). 테스트에서 시간을 바꿔 넣는다
 */
class VoiceConversation(private val now: () -> Long = System::currentTimeMillis) {

    // ── 상태 ──

    /** "어떤 물건?"을 물은 시각. 대답을 기다리지 않으면 null */
    private var askedAtMs: Long? = null

    /** "어떤 물건?"을 물어 놓고 대답을 기다리는 중인가 (시간이 지났으면 false) */
    val awaitingTarget: Boolean
        get() = askedAtMs?.let { now() - it <= ANSWER_WINDOW_MS } == true

    /** 이번 한 마디에서 이미 stop을 보냈는가 */
    private var stopSentThisTurn = false

    // ── 공개 API ──

    /** 버튼을 눌러 새로 듣기 시작할 때 부른다. */
    fun startTurn() {
        stopSentThisTurn = false
    }

    /**
     * 말하는 도중의 받아쓰기. 멈춤 낱말이 처음 들렸을 때만 [RobotCommand.Stop]을 돌려준다.
     * 그 밖의 명령은 문장이 끝날 때까지 기다린다("앞으로… 가지 마"처럼 뒤에서 뜻이 바뀔 수 있어서).
     */
    fun onPartial(text: String): RobotCommand? {
        if (stopSentThisTurn || !VoiceCommandParser.isStop(text)) return null
        stopSentThisTurn = true
        askedAtMs = null
        return RobotCommand.Stop
    }

    /**
     * 문장이 끝났을 때의 받아쓰기 후보들. 음성 인식기는 비슷한 후보를 여러 개 주므로
     * (예: "이리 와", "이리와", "일이 와") 앞에서부터 보고 처음으로 알아들은 것을 쓴다.
     *
     * @return 보낼 명령이 있으면 [VoiceResult.Understood].
     *   partial에서 이미 stop을 보냈다면 다시 보내지 않도록 null을 돌려준다.
     */
    fun onFinal(candidates: List<String>): VoiceResult? {
        if (stopSentThisTurn) return null

        val wasAwaiting = awaitingTarget
        askedAtMs = null

        // "어떤 물건?" 다음이면 짧은 대답("휴대폰", "약이요")만으로 된다. 단, 멈춤이 섞여 있으면 멈춤이 이긴다.
        if (wasAwaiting && candidates.none(VoiceCommandParser::isStop)) {
            candidates.firstNotNullOfOrNull(VoiceCommandParser::answerTarget)?.let {
                return VoiceResult.Understood(RobotCommand.Grab(it))
            }
        }

        val results = candidates.map(VoiceCommandParser::parse)
        val result = results.firstOrNull { it is VoiceResult.Understood }
            ?: results.firstOrNull { it is VoiceResult.AskTarget }
            ?: VoiceResult.NotUnderstood

        if (result is VoiceResult.AskTarget) askedAtMs = now()
        return result
    }

    /** 화면을 나가거나 오류가 나면 기다리던 질문을 잊는다. */
    fun reset() {
        askedAtMs = null
        stopSentThisTurn = false
    }

    companion object {
        /** "어떤 물건?"을 물은 뒤 대답으로 받아 주는 시간 */
        const val ANSWER_WINDOW_MS = 60_000L
    }
}
