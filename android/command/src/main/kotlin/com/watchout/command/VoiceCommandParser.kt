// 받아쓴 글자 → 로봇카 명령 (#69 워치 음성 명령). 상태 없는 순수 함수 모음.
// 멈춤 → 재롱 → 집으로 → 가져오기 → 옆걸음 → 회전 → 따라오라는 말(다가오기) → 이동 → 다가오기 순서로 낱말을 찾고, 멈춤 단어는 섞여 있어도 이긴다.
// VoiceResult(알아들음·물건 묻기·모름), VoiceCommandParser(해석, 멈춤 검사, 물건·짧은 대답 찾기).
package com.watchout.command

// ── 해석 결과 ──

/** 말 한 마디를 해석한 결과 */
sealed interface VoiceResult {
    /** 알아들었다. 이 명령을 보내면 된다. */
    data class Understood(val command: RobotCommand) : VoiceResult

    /** "가져다줘"는 들었는데 물건 이름이 없다. "어떤 물건?" 하고 다시 묻는다. */
    data object AskTarget : VoiceResult

    /** 알아듣지 못했다. 명령을 보내지 않고 화면·진동으로 알린다. */
    data object NotUnderstood : VoiceResult
}

/**
 * 받아쓴 글자 → 로봇카 명령. 상태가 없는 순수 함수 모음이라 같은 말은 언제나 같은 결과다.
 *
 * 규칙(#69 이슈 본문 기준): 공백·문장 부호를 지운 뒤 아래 순서대로 낱말이 들어 있는지 본다.
 * **순서가 중요하다.** 앞 규칙이 이긴다.
 *
 * 1. 멈춤     — 다른 말과 섞여 있어도 stop ("이리 와 아니 멈춰" → stop)
 * 1-1. 재롱   — "재롱 2·두 번째·묘기·개인기·재주" → 재롱 2, "재롱·춤춰·댄스" → 재롱 1 (#252). "춤"만은 보지 않는다("멈춤"에 들어 있다)
 * 1-2. 집으로 — "집으로·집에 가·제자리로·충전하러" → 집 가기 (2026-12-15 사용자: "집으로 가"를 못 알아들음).
 *        "집에 있는 리모컨 가져와"처럼 집이 장소로만 나오는 말은 가져오기로 가게 "집에" 뒤에 가기 말이 붙을 때만 본다
 * 2. 가져오기 — "가져다·갖다·…" + 물건. 물건이 없으면 [VoiceResult.AskTarget]
 * 2-1. 옆걸음 — "옆으로·비켜·옆걸음" + 왼쪽/오른쪽 → [STRAFE_CM] 옆걸음(버튼과 같은 10cm). 방향이 없으면 다음 규칙으로
 * 3. 회전     — "돌아·회전·돌려" + 방향. "뒤로 돌아"가 5번(뒤로 이동)보다 먼저 걸리도록 앞에 둔다.
 * 4. "따라와"     — 따라오기 명령은 앱에서 뺐다(2026-12-15). 같은 뜻이라 다가오기로 보낸다. "따라와"의 "와"가 5번에 걸리지 않게 여기 둔다
 * 5. 이동     — "앞으로/뒤로" + "가·와·이동"
 * 6. 다가오기 — "이리 와" 같은 말. "와"만 있는 짧은 말은 5번 뒤에 둬야 "앞으로 와"가 이동이 된다.
 */
object VoiceCommandParser {
    // ── 낱말 목록 ──

    /** 🐶 물어와(인형 물어오기, #325). "물어봐"(묻기)는 넣지 않는다. "물어와 줘"의 "와줘"가 이리 와로 가지 않게 먼저 본다 */
    private val FETCH_WORDS = listOf("물어와", "물어오", "물어다")
    private val STOP_WORDS = listOf("멈춰", "멈춰라", "멈추세요", "정지", "스톱", "스탑", "그만")
    private val GRAB_WORDS = listOf("가져다", "갖다", "가져와", "가지고와", "집어")
    private val TURN_WORDS = listOf("돌아", "회전", "돌려")
    private val FOLLOW_WORDS = listOf("따라와", "따라오", "따라다")
    private val MOVE_VERBS = listOf("가", "와", "이동")
    // 재롱 2 (띄어쓰기는 normalize가 뺀다). "재롱이"는 받아쓰기가 "재롱 2"를 이렇게 적을 때가 있어서.
    // "2번"·"두 번째"만으로는 보지 않는다 ("2번 돌아"는 회전)
    private val DANCE2_WORDS = listOf("재롱2", "재롱둘", "재롱이", "두번째춤", "두번째재롱", "묘기", "개인기", "재주")
    private val DANCE_WORDS = listOf("재롱", "춤춰", "춤추", "춤을", "댄스")
    private val HOME_WORDS = listOf("집으로", "집에가", "집에들어가", "집에돌아가", "제자리로", "충전하러", "충전해")
    private val STRAFE_WORDS = listOf("옆으로", "비켜", "옆걸음")
    private val APPROACH_WORDS = listOf("이리와", "이리로와", "여기로와", "여기와", "와줘", "와봐", "오세요", "이리오")

    /**
     * 물건 낱말을 **긴 것부터** 찾는다.
     * "휴대폰"에는 "폰"이, "약통"에는 "약"이 들어 있어서 짧은 것부터 보면 엉뚱한 낱말에 걸릴 수 있다.
     */
    private val TARGET_WORDS: List<Pair<String, GrabTarget>> =
        GrabTarget.entries
            .flatMap { target -> target.words.map { it to target } }
            .sortedByDescending { it.first.length }

    /** 물건 이름 뒤에 붙어도 되는 말. 이 밖의 글자가 붙으면("약속") 다른 낱말이다 */
    private val ANSWER_ENDINGS = setOf(
        "", "요", "이요", "이에요", "예요", "에요", "을", "를", "이", "가", "은", "는", "도", "좀", "이랑", "랑", "하고",
    )

    // ── 명령 값 ──

    const val TURN_LEFT_DEG = 90
    const val TURN_RIGHT_DEG = -90
    const val TURN_BACK_DEG = 180
    const val MOVE_CM = 30

    /** 옆걸음 거리. 폰·워치 옆걸음 버튼과 같다 (#122) */
    const val STRAFE_CM = 10

    /** 대답으로 볼 최대 낱말 수 ("휴대폰 좀 줘" = 3) */
    const val MAX_ANSWER_WORDS = 3

    // ── 공개 API ──

    /**
     * 공백·문장 부호·기호를 지우고 영문은 소문자로 바꾼다. 한글·영문·숫자만 남는다.
     * 음성 인식기가 "이리 와." / "이리와!" 처럼 띄어쓰기·부호를 제멋대로 붙이기 때문이다.
     */
    fun normalize(text: String): String =
        text.filter { it.isLetterOrDigit() }.lowercase()

    /** 멈춤 낱말이 있는가. 중간 받아쓰기(partial)에서 문장이 끝나기 전에 바로 멈추려고 따로 둔다. */
    fun isStop(text: String): Boolean = normalize(text).containsAny(STOP_WORDS)

    /** 말에서 물건 이름만 찾는다. "어떤 물건?" 다음 대답("휴대폰")을 받을 때 쓴다. */
    fun findTarget(text: String): GrabTarget? {
        val t = normalize(text)
        return TARGET_WORDS.firstOrNull { (word, _) -> word in t }?.second
    }

    /**
     * "무엇을 가져올까요?"에 대한 **짧은 대답**에서만 물건을 찾는다 (#138).
     * [findTarget]은 글자가 들어 있기만 하면 찾아서 "내일 약속 있어"의 "약"도 약으로 본다.
     * 여기서는 낱말이 [MAX_ANSWER_WORDS]개 이하이고, 물건 이름 뒤에 조사("이요"·"을"·"좀" 등)만 붙은 낱말이 있을 때만 대답으로 본다.
     * 대답이 아니면 null → 보통 문장으로 해석한다 (채팅은 AI가 앞 대화를 보고 판단).
     */
    fun answerTarget(text: String): GrabTarget? {
        val words = text.split(Regex("[^\\p{L}\\p{N}]+")).filter { it.isNotEmpty() }.map { it.lowercase() }
        if (words.isEmpty() || words.size > MAX_ANSWER_WORDS) return null
        return words.firstNotNullOfOrNull { word ->
            TARGET_WORDS.firstOrNull { (name, _) ->
                word.startsWith(name) && word.removePrefix(name) in ANSWER_ENDINGS
            }?.second
        }
    }

    /** 말 한 마디를 해석한다. 위 규칙 1~6을 차례로 본다. */
    fun parse(text: String): VoiceResult {
        val t = normalize(text)
        if (t.isEmpty()) return VoiceResult.NotUnderstood

        // 1. 멈춤
        if (t.containsAny(STOP_WORDS)) return understood(RobotCommand.Stop)

        // 1-0. 물어와 (#325): 물건을 묻지 않고 인형 물어오기
        if (t.containsAny(FETCH_WORDS)) return understood(RobotCommand.FetchGame)

        // 1-1. 재롱잔치 (#252) — 재롱 2를 먼저 본다 ("재롱 2 해 줘"에는 "재롱"도 들어 있다)
        if (t.containsAny(DANCE2_WORDS)) return understood(RobotCommand.Show(ShowKind.DANCE2))
        if (t.containsAny(DANCE_WORDS)) return understood(RobotCommand.Show(ShowKind.DANCE))

        // 1-2. 집으로
        if (t.containsAny(HOME_WORDS)) return understood(RobotCommand.GoHome)

        // 2. 가져오기
        if (t.containsAny(GRAB_WORDS)) {
            val target = findTarget(t) ?: return VoiceResult.AskTarget
            return understood(RobotCommand.Grab(target))
        }

        // 2-1. 옆걸음 — 방향이 있을 때만 ("왼쪽으로 돌아"는 옆 말이 없어 회전으로 간다)
        if (t.containsAny(STRAFE_WORDS)) {
            when {
                "왼쪽" in t -> return understood(RobotCommand.Strafe(STRAFE_CM))
                "오른쪽" in t -> return understood(RobotCommand.Strafe(-STRAFE_CM))
            }
        }

        // 3. 회전 — 방향이 없으면("돌아와") 회전이 아니므로 다음 규칙으로 넘어간다.
        if (t.containsAny(TURN_WORDS)) {
            turnAngle(t)?.let { return understood(RobotCommand.Turn(it)) }
        }

        // 4. "따라와" → 다가오기 (따라오기 명령은 없앰, 2026-12-15)
        if (t.containsAny(FOLLOW_WORDS)) return understood(RobotCommand.Approach)

        // 5. 이동
        if (t.containsAny(MOVE_VERBS)) {
            when {
                "앞으로" in t -> return understood(RobotCommand.Move(MOVE_CM))
                "뒤로" in t -> return understood(RobotCommand.Move(-MOVE_CM))
            }
        }

        // 6. 다가오기
        if (t.containsAny(APPROACH_WORDS)) return understood(RobotCommand.Approach)

        return VoiceResult.NotUnderstood
    }

    // ── 내부 ──

    private fun turnAngle(t: String): Int? = when {
        "왼쪽" in t -> TURN_LEFT_DEG
        "오른쪽" in t -> TURN_RIGHT_DEG
        "뒤로" in t || "반대" in t -> TURN_BACK_DEG
        else -> null
    }

    private fun understood(command: RobotCommand) = VoiceResult.Understood(command)

    private fun String.containsAny(words: List<String>) = words.any { it in this }
}
