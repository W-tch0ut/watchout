// 💬 펫 채팅 (#113): 사용자가 한 말(글자) → 로봇카 명령 + 펫의 짧은 답장.
// 정해진 낱말 해석기(VoiceConversation)로 먼저 알아듣고, 못 알아들은 말만 서버 AI(PetBrain)에 묻는다.
// ChatRole·ChatMessage(대화 한 줄), PetAnswer, PetBrain, OfflineException, ChatEngine. 안드로이드 없이 PC에서 테스트한다.
package com.watchout.command

// ── 대화 모양 ──

/** 대화 한 줄을 누가 말했나 */
enum class ChatRole { USER, PET }

/**
 * 대화 한 줄.
 * @property commandLabel 이 말로 로봇카에 보낸 명령 ("이리 와" 등). 없으면 null
 * @property fromWatch 사용자가 워치로 말했는가 (화면에 ⌚ 표시)
 */
data class ChatMessage(
    val role: ChatRole,
    val text: String,
    val timeMs: Long,
    val commandLabel: String? = null,
    val fromWatch: Boolean = false,
)

/** AI의 대답 */
data class PetAnswer(val reply: String, val command: RobotCommand?)

/** 인터넷이 없어 서버 AI에 물을 수 없다 (#113: "인터넷 연결을 확인해 주세요") */
class OfflineException : Exception("offline")

/** 서버의 AI. 못 알아들은 말만 여기로 온다. 인터넷이 없으면 [OfflineException], 서버가 실패하면 다른 예외 */
fun interface PetBrain {
    suspend fun ask(text: String, history: List<ChatMessage>): PetAnswer
}

// ── 대화 엔진 ──

/**
 * 대화를 이어 가며 명령을 보낸다.
 *
 * 1. 먼저 정해진 낱말 해석기([VoiceConversation])로 알아들어 본다. 빠르고, 인터넷이 필요 없고, 돈이 안 든다.
 * 2. 못 알아들은 말만 [PetBrain](서버의 AI)에 묻는다. "핸드폰 어디 있지? 좀 갖다줄래" 같은 자연스러운 말.
 * 3. AI가 준 명령도 [RobotCommand.fromWire]로 **한 번 더 검사**한다 (정해진 명령·물건만, 숫자 범위 제한).
 *
 * @param send 로봇카로 명령을 보낸다. 보냈으면 true, 로봇카가 연결돼 있지 않으면 false
 */
class ChatEngine(
    private val brain: PetBrain?,
    private val send: (RobotCommand) -> Boolean,
    private val now: () -> Long = System::currentTimeMillis,
) {
    /** "무엇을 가져올까요?" 뒤 1분 안의 짧은 대답만 물건으로 본다. 그 밖의 말은 AI가 앞 대화(질문 포함)를 보고 판단한다 (#138) */
    private val conversation = VoiceConversation(now)

    // ── 공개 API ──

    /**
     * 한 마디 처리. 사용자 말과 펫 답장 두 줄을 돌려준다.
     * @param history 앞 대화 (AI에게 앞뒤 사정을 알려 주려고)
     */
    suspend fun handle(text: String, history: List<ChatMessage>, fromWatch: Boolean = false): List<ChatMessage> {
        val said = text.trim()
        val user = ChatMessage(ChatRole.USER, said, now(), fromWatch = fromWatch)
        if (said.isEmpty()) return emptyList()

        conversation.startTurn()
        val answer = when (val r = conversation.onFinal(listOf(said))) {
            is VoiceResult.Understood -> PetAnswer(localReply(r.command), r.command)
            VoiceResult.AskTarget -> PetAnswer("무엇을 가져올까요? 휴대폰, 약, 리모컨, 안경, 컵 중에 말해 주세요.", null)
            else -> askBrain(said, history)
        }
        val label = answer.command?.let(::label)
        val sent = answer.command?.let(send) ?: true
        val reply = if (sent) answer.reply else "${answer.reply}\n(로봇카가 연결돼 있지 않아서 움직이지 못했어요)"
        return listOf(user.copy(commandLabel = label), ChatMessage(ChatRole.PET, reply, now(), label))
    }

    // ── 내부 ──

    private suspend fun askBrain(text: String, history: List<ChatMessage>): PetAnswer {
        val b = brain ?: return PetAnswer(NOT_UNDERSTOOD, null)
        return try {
            b.ask(text, history.takeLast(HISTORY))
        } catch (_: OfflineException) {
            PetAnswer(OFFLINE, null)
        } catch (_: Exception) {
            PetAnswer("지금은 그 말을 알아듣기 어려워요. '이리 와', '멈춰'처럼 말해 주세요.", null)
        }
    }

    companion object {
        /** AI에 함께 보내는 앞 대화 줄 수 */
        const val HISTORY = 6
        const val OFFLINE = "인터넷 연결을 확인해 주세요. 지금은 '이리 와', '멈춰' 같은 말만 알아들어요"
        const val NOT_UNDERSTOOD = "잘 못 알아들었어요. '이리 와', '멈춰', '휴대폰 가져와'처럼 말해 주세요."

        /** 명령을 화면에 보일 짧은 이름 ("이리 와", "휴대폰 가져오기" 등) */
        fun label(c: RobotCommand): String = when (c) {
            RobotCommand.Stop -> "멈춰"
            RobotCommand.Approach -> "이리 와"
            RobotCommand.Follow -> "따라와"
            is RobotCommand.Grab -> "${c.target.label} 가져오기"
            is RobotCommand.Turn -> when {
                c.angleDeg >= 180 || c.angleDeg <= -180 -> "뒤로 돌기"
                c.angleDeg > 0 -> "왼쪽으로 돌기"
                else -> "오른쪽으로 돌기"
            }
            is RobotCommand.Move -> if (c.distCm > 0) "앞으로 ${c.distCm}cm" else "뒤로 ${-c.distCm}cm"
        }

        /** 낱말 해석기로 알아들었을 때 펫의 답장 */
        fun localReply(c: RobotCommand): String = when (c) {
            RobotCommand.Stop -> "멈췄어요."
            RobotCommand.Approach -> "지금 갈게요."
            RobotCommand.Follow -> "따라갈게요."
            is RobotCommand.Grab -> "${c.target.label} 가져올게요."
            else -> "${label(c)} 할게요."
        }
    }
}
