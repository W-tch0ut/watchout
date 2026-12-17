// 폰 ↔ 워치 메시지 규약 (Wear OS Data Layer): 경로 이름과 각 메시지 JSON 만들기·읽기.
// 로봇카 연결 상태, 빛 신호 알림(#125), 갤럭시 낙상 흉내(#141), 내 제스처 목록·등록(#110), 펫 채팅(#113) 경로.
// 로봇카와 말하는 것은 폰뿐이고, 워치는 폰을 거친다. 폰 ↔ 로봇카 규약은 CarProtocol.kt.
package com.watchout.gesture

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole

/**
 * 폰 ↔ 워치 메시지 규약 (Wear OS Data Layer).
 *
 * 역할 나눔:
 * - **폰**이 로봇카를 찾고 MQTT로 연결한다. 로봇카와 말하는 것은 폰뿐이다.
 * - **워치**는 센서(제스처·낙상)만 맡는다. 알아들은 명령·낙상 의심을 폰에 보내면 폰이 로봇카에 전달한다.
 * - 제스처 등록도 폰 화면에서 시작하고, 워치는 시연을 녹화한다 (손짓하는 손으로 워치를 누르지 않아도 되게).
 *
 * 두 가지 통로를 쓴다.
 * - **데이터 항목(DataItem)**: 마지막 값이 남는 "상태". 한쪽이 꺼져 있다가 켜져도 마지막 값을 받는다.
 * - **메시지(Message)**: 한 번 보내고 끝나는 "사건". 상대가 연결돼 있지 않으면 사라진다.
 *
 * | 경로 | 종류 | 방향 | 내용 |
 * |---|---|---|---|
 * | [PATH_STATUS] | 데이터 | 폰 → 워치 | 로봇카 연결 상태 `{"state":"connected","car":"데모 로봇카","msg":"사용자 쪽으로 다가갑니다","car_state":"moving","at_owner":true,"ts":..}` (`at_owner`는 주인 앞일 때만, #297) |
 * | [PATH_GESTURES] | 데이터 | 워치 → 폰 | 내 제스처 목록 ([gestureList]) |
 * | [MSG_CMD] | 메시지 | 워치 → 폰 | 명령 ([CarProtocol.command] 그대로) → 폰이 로봇카에 전달 |
 * | [MSG_FALL] | 메시지 | 워치 → 폰 | 낙상 의심 ([CarProtocol.fallSuspected] 그대로) → 폰이 로봇카에 전달 |
 * | [MSG_FALL_RESULT] | 메시지 | 폰 → 워치 | 로봇카가 보낸 낙상 확인 결과 그대로 |
 * | [MSG_REG] | 메시지 | 폰 → 워치 | 제스처 등록 조작 ([regStart], [regAction], [regDelete]) |
 * | [MSG_REG_STATE] | 메시지 | 워치 → 폰 | 제스처 등록 진행 상황 ([regState]) |
 * | [MSG_BEACON] | 메시지 | 폰 → 워치 | 폰(채팅·버튼)이 로봇카에 보낸 명령 이름 `{"cmd":"approach"}` → 워치 빛 신호 켜기/끄기 ([beaconNotice], #125) |
 * | [MSG_CMD_BLOCKED] | 메시지 | 폰 → 워치 | 워치 명령을 폰이 막음 `{"cmd":"approach","why":"…"}` → 워치가 빛 신호를 되돌리고 까닭을 보임 ([cmdBlocked], #300) |
 * | [MSG_SAMSUNG_SIM] | 메시지 | 폰 → 워치 | 개발자 모드: 갤럭시 낙상 알림 흉내 `{"answer":"none"}`·`{"answer":"ok"}` ([samsungSim], #141) |
 *
 * 데이터 항목은 내용이 같으면 다시 전달되지 않는다. 그래서 상태에는 매번 ts를 넣는다.
 * 데이터 항목 안에는 글자 하나를 [KEY_JSON]으로 넣고, 메시지는 UTF-8 글자를 그대로 보낸다.
 */
object WatchLink {
    // ── 경로: 로봇카 연결·명령·낙상 ──

    const val PATH_STATUS = "/watchout/status"
    const val PATH_GESTURES = "/watchout/gestures"
    const val MSG_CMD = "/watchout/msg/cmd"
    const val MSG_FALL = "/watchout/msg/fall"
    const val MSG_FALL_RESULT = "/watchout/msg/fall_result"
    const val MSG_REG = "/watchout/msg/reg"
    const val MSG_REG_STATE = "/watchout/msg/reg_state"

    /** 폰 → 워치: 폰에서 로봇카로 명령을 보냈다 (빛 신호 켜기/끄기, #125). 내용은 [beaconNotice] */
    const val MSG_BEACON = "/watchout/msg/beacon"

    /** 폰 → 워치: 워치가 보낸 명령을 폰이 막았다 (#300). 내용은 [cmdBlocked] */
    const val MSG_CMD_BLOCKED = "/watchout/msg/cmd_blocked"

    /** 폰 → 워치: 개발자 모드 "갤럭시 낙상 알림 흉내" (#141). 내용은 [samsungSim] */
    const val MSG_SAMSUNG_SIM = "/watchout/msg/samsung_sim"

    // ── 경로: 제스처 백업·옮기기 (#110). 내용은 워치 제스처 파일(JSON) 그대로라 폰은 열어 보지 않는다 ──

    /** 폰 → 워치: 제스처 전체를 보내 줘 (내용 없음) */
    const val MSG_GESTURES_EXPORT = "/watchout/msg/gestures_export"

    /** 워치 → 폰: 제스처 전체 (JSON). 너무 크면 [GESTURES_TOO_BIG] */
    const val MSG_GESTURES_DATA = "/watchout/msg/gestures_data"

    /** 폰 → 워치: 제스처를 이것으로 바꿔 (JSON). "[]"이면 모두 지운다 */
    const val MSG_GESTURES_IMPORT = "/watchout/msg/gestures_import"

    /** 메시지 하나의 크기 한도(약 100KB)보다 조금 작게. 제스처 6~8개쯤 */
    const val MAX_GESTURES_BYTES = 90_000

    // ── 경로: 펫 채팅 (#113) ──

    /** 폰 → 워치: 최근 대화 (DataItem, [chatList]가 만든 JSON 배열) */
    const val PATH_CHAT = "/watchout/chat"

    /** 워치 → 폰: 사용자가 워치로 한 말 (글자) */
    const val MSG_CHAT = "/watchout/msg/chat"

    /** 워치 → 폰: 워치로 녹음한 짧은 말 (m4a 바이트). 폰이 서버 음성 인식으로 글자로 바꿔 채팅에 넣는다 */
    const val MSG_VOICE = "/watchout/msg/voice"

    /** 워치 → 폰: 받아쓰기만 해 줘 (m4a 바이트). 워치가 글자를 확인한 뒤 [MSG_CHAT]으로 보낸다 (메시지 앱처럼) */
    const val MSG_VOICE_PREVIEW = "/watchout/msg/voice_preview"

    /** 폰 → 워치: [MSG_VOICE_PREVIEW]를 받아쓴 글자. 못 알아들었으면 빈 글자 */
    const val MSG_VOICE_TEXT = "/watchout/msg/voice_text"

    // ── 경로: 앱 모드·펫 프로필 ──

    /** 폰 → 워치: 폰 앱 모드 ("patient" / "guardian" / ""). 보호자 모드면 워치는 감지를 끄고 안내만 */
    const val PATH_ROLE = "/watchout/role"

    /** 폰 → 워치: 로봇카 프로필 사진 (DataItem, [KEY_IMAGE]에 96px JPEG. 빈 배열이면 기본 그림) */
    const val PATH_PET_AVATAR = "/watchout/pet_avatar"
    const val KEY_IMAGE = "image"
    const val KEY_NAME = "name"

    // ── 그 밖의 이름·한도 ──

    /** 워치 앱이 설치돼 있으면 알리는 이름 (wear/res/values/wear.xml). 폰이 튜토리얼에서 설치 여부를 본다 */
    const val WATCH_APP_CAPABILITY = "watchout_watch_app"

    /** [MSG_GESTURES_DATA]: 제스처가 [MAX_GESTURES_BYTES]보다 커서 못 보낼 때 대신 보내는 글자 */
    const val GESTURES_TOO_BIG = "too_big"

    /** 데이터 항목 안에 글자 하나를 넣는 열쇠 */
    const val KEY_JSON = "json"

    /** 제스처 등록: 이만큼 시연해야 저장할 수 있다 / 이만큼이면 충분하다 */
    const val MIN_SAMPLES = 3
    const val GOOD_SAMPLES = 5

    // ── 로봇카 연결 상태 (폰 → 워치) ──

    /**
     * [carState]는 로봇카가 `status`로 보낸 `state`(idle·moving·checking 등) 그대로다 (#105).
     * 워치는 이걸 보고 "이리 와" 빛 신호를 로봇카가 도착하면 끈다. 모르면 null → JSON에 넣지 않는다.
     * (`state`는 폰 ↔ 로봇카 **연결** 상태라서 로봇카가 하는 일과 다르다. 그래서 이름을 나눴다)
     * [carAtOwner]는 로봇카가 주인 앞인지(차 `at_owner`, #297). 워치는 이걸 보고 가져와·물어와 빛을 켜지 않는다.
     */
    fun status(
        state: LinkState,
        carName: String?,
        message: String,
        ts: Long,
        carState: String? = null,
        carAtOwner: Boolean = false,
    ): String = Json.obj(
        linkedMapOf<String, Any?>("state" to state.id, "car" to carName, "msg" to message).apply {
            if (carState != null) put("car_state", carState)
            // 로봇카가 주인 앞이면 워치가 가져와·물어와 빛을 켜지 않는다 (#297). 아니면 넣지 않는다 (옛 워치와 같게)
            if (carAtOwner) put("at_owner", true)
            put("ts", ts)
        },
    )

    fun parseStatus(text: String): WatchStatus? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        val state = LinkState.fromId(m["state"] as? String ?: return null) ?: return null
        return WatchStatus(
            state, m["car"] as? String, m["msg"] as? String ?: "", m["car_state"] as? String,
            carAtOwner = m["at_owner"] == true,
        )
    }

    // ── 폰에서 보낸 명령 → 워치 빛 신호 (폰 → 워치, #125) ──

    /**
     * 폰(채팅·버튼·음성)이 로봇카에 [commandJson]을 보냈을 때 워치에 알릴 내용. 알릴 필요가 없으면 null.
     *
     * 워치 빛 신호(#102)는 워치에서 보낸 명령일 때만 켜졌다. 폰에서 보낸 "이리 와"도 워치가 깜빡여야
     * 로봇카가 빛으로 주인을 찾을 수 있어서, 폰이 이 메시지로 워치에 알려 준다.
     * 켤지 끌지는 워치에서 보낼 때와 같은 규칙([BeaconBlinker.startsFor]·[BeaconBlinker.stopsFor])을 워치가 다시 쓴다.
     *
     * - "이리 와"는 로봇카에 **실제로 보냈을 때만**([sentToCar]) 알린다. 로봇카가 안 오는데 깜빡이면 안 되기 때문이다.
     * - 다른 명령(멈춰 등)은 못 보냈어도 알린다. 빛을 끄는 쪽은 언제 해도 안전하다.
     * - 명령 형식이 아니면 null.
     * - 내용은 명령 이름만 담는다 (시각·출처 등은 워치에 필요 없다).
     * - 가져와·물어와는 로봇카가 주인 앞([carAtOwner])이면 알리지 않는다: 사람을 다시 찾지 않으니 빛이 필요 없다 (#297).
     */
    fun beaconNotice(commandJson: String, sentToCar: Boolean, carAtOwner: Boolean = false): String? {
        val wireCmd = BeaconBlinker.wireCmdOf(commandJson) ?: return null
        if (BeaconBlinker.startsFor(wireCmd) && !sentToCar) return null
        if (BeaconBlinker.startsFor(wireCmd) && !BeaconBlinker.startsFor(wireCmd, carAtOwner)) return null
        return Json.obj(linkedMapOf("cmd" to wireCmd))
    }

    /** 워치: [MSG_BEACON] 내용에서 명령 이름을 꺼낸다. 형식이 틀리면 null → 아무것도 안 한다 */
    fun parseBeaconNotice(text: String): String? = BeaconBlinker.wireCmdOf(text)

    // ── 폰이 막은 워치 명령 (폰 → 워치, #300) ──

    /** 폰이 막은 워치 명령 하나: 명령 이름과 보여 줄 까닭 */
    data class CmdBlocked(val cmd: String, val why: String)

    /**
     * 폰: 워치가 보낸 [commandJson]을 로봇카로 보내지 않았다고 알릴 내용 (#300). 명령 형식이 아니면 null.
     * 명령 이름과 까닭만 담는다 (제스처 이름·시각은 워치가 안다).
     */
    fun cmdBlocked(commandJson: String, why: String): String? {
        val wireCmd = BeaconBlinker.wireCmdOf(commandJson) ?: return null
        return Json.obj(linkedMapOf("cmd" to wireCmd, "why" to why))
    }

    /** 워치: [MSG_CMD_BLOCKED] 내용을 읽는다. 형식이 틀리면 null */
    fun parseCmdBlocked(text: String): CmdBlocked? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        val cmd = m["cmd"] as? String ?: return null
        return CmdBlocked(cmd, m["why"] as? String ?: "")
    }

    // ── 갤럭시 낙상 알림 흉내 (폰 → 워치, 개발자 모드 #141) ──

    /**
     * 폰: 갤럭시 낙상 알림 흉내 요청 (#141).
     * @param answerOk true면 흉내 알림이 뜬 뒤 "괜찮아요"를 누른 것처럼, false면 응답 없이 시간이 지난 것처럼
     */
    fun samsungSim(answerOk: Boolean): String = Json.obj(linkedMapOf("answer" to if (answerOk) "ok" else "none"))

    /** 워치: [MSG_SAMSUNG_SIM] 내용 → "괜찮아요"면 true, 응답 없음이면 false, 형식이 틀리면 null */
    fun parseSamsungSim(text: String): Boolean? =
        when (runCatching { Json.parseFlat(text)["answer"] }.getOrNull()) {
            "ok" -> true
            "none" -> false
            else -> null
        }

    // ── 펫 채팅 한 줄 (폰 파일·서버·워치가 같이 쓰는 모양, #113, #215) ──

    /**
     * 채팅 한 줄의 키 → 값. 폰 파일(`ChatStore`)·서버(Firestore `ChatCloud`, 보안 규칙 `firebase/firestore.rules`)·
     * 워치([PATH_CHAT])가 모두 이 키를 쓴다. **키를 바꾸면 보안 규칙도 같이 바꾼다.**
     * 키: r("u" 사용자 / "p" 펫), t(글), ts(보낸 시각 ms), c(로봇카 명령 이름, 없으면 null), w(워치에서 보냄).
     * @param maxText 글을 이만큼까지만 (서버 저장 한도)
     */
    fun chatFields(m: ChatMessage, maxText: Int = Int.MAX_VALUE): Map<String, Any?> = linkedMapOf(
        "r" to if (m.role == ChatRole.USER) "u" else "p",
        "t" to m.text.take(maxText),
        "ts" to m.timeMs,
        "c" to m.commandLabel,
        "w" to m.fromWatch,
    )

    /**
     * 키로 값을 읽는 함수 → 채팅 한 줄. 없는 값은 기본값으로.
     * @param fallbackTs 시각이 없거나 0일 때 쓸 값
     */
    fun chatMessage(get: (String) -> Any?, fallbackTs: Long = 0L): ChatMessage = ChatMessage(
        role = if (get("r") == "u") ChatRole.USER else ChatRole.PET,
        text = get("t") as? String ?: "",
        timeMs = (get("ts") as? Number)?.toLong()?.takeIf { it > 0 } ?: fallbackTs,
        commandLabel = get("c") as? String,
        fromWatch = get("w") as? Boolean ?: false,
    )

    /** 폰 → 워치: 최근 대화 ([PATH_CHAT]에 넣는 JSON 배열) */
    fun chatList(messages: List<ChatMessage>): String = Json.arr(messages.map { chatFields(it) })

    /** 워치: [PATH_CHAT] 내용 → 대화. 형식이 틀리면 null (그대로 둔다) */
    fun parseChatList(text: String): List<ChatMessage>? =
        runCatching { Json.parseFlatArray(text).map { m -> chatMessage(m::get) } }.getOrNull()

    // ── 내 제스처 목록 (워치 → 폰) ──

    /** 한 줄에 제스처 하나: `id<TAB>이름<TAB>명령id<TAB>시연 횟수`. (규약 JSON이 목록을 못 담아서 줄로 나눈다) */
    fun gestureList(gestures: List<GestureSummary>): String = gestures.joinToString("\n") { g ->
        listOf(g.id, g.name, g.command.id, g.samples.toString()).joinToString("\t") { it.replace('\t', ' ').replace('\n', ' ') }
    }

    fun parseGestureList(text: String): List<GestureSummary> = text.lines().mapNotNull { line ->
        val parts = line.split('\t')
        if (parts.size != 4) return@mapNotNull null
        val command = CarCommand.fromId(parts[2]) ?: return@mapNotNull null
        GestureSummary(parts[0], parts[1], command, parts[3].toIntOrNull() ?: 0)
    }

    // ── 제스처 등록 (폰 ↔ 워치) ──

    /** 폰 → 워치: [name] 제스처를 [command]에 연결해서 등록을 시작한다 */
    fun regStart(name: String, command: CarCommand): String =
        Json.obj(linkedMapOf("action" to RegAction.START.id, "name" to name, "command" to command.id))

    /** 폰 → 워치: 시연 한 번 녹화 / 저장 / 취소 */
    fun regAction(action: RegAction): String {
        require(action != RegAction.START && action != RegAction.DELETE) { "시작·삭제는 regStart·regDelete로 만든다" }
        return Json.obj(linkedMapOf("action" to action.id))
    }

    /** 폰 → 워치: 제스처 지우기 */
    fun regDelete(id: String): String = Json.obj(linkedMapOf("action" to RegAction.DELETE.id, "id" to id))

    fun parseRegRequest(text: String): RegRequest? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        val action = RegAction.fromId(m["action"] as? String ?: return null) ?: return null
        return when (action) {
            RegAction.START -> {
                val name = m["name"] as? String ?: return null
                val command = CarCommand.fromId(m["command"] as? String ?: return null) ?: return null
                RegRequest(action, name = name, command = command)
            }
            RegAction.DELETE -> RegRequest(action, id = m["id"] as? String ?: return null)
            else -> RegRequest(action)
        }
    }

    /** 워치 → 폰: 등록 진행 상황 */
    fun regState(state: RegState): String = Json.obj(
        linkedMapOf(
            "phase" to state.phase.id,
            "name" to state.name,
            "count" to state.count,
            "seconds" to state.secondsLeft,
            "msg" to state.message,
            "note" to state.note,
        ),
    )

    fun parseRegState(text: String): RegState? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        val phase = RegPhase.fromId(m["phase"] as? String ?: return null) ?: return null
        return RegState(
            phase = phase,
            name = m["name"] as? String ?: "",
            count = (m["count"] as? Number)?.toInt() ?: 0,
            secondsLeft = (m["seconds"] as? Number)?.toInt() ?: 0,
            message = m["msg"] as? String ?: "",
            note = m["note"] as? String ?: "",
        )
    }
}

// ── 메시지를 읽은 값과 이름표 ──

/** 로봇카 연결 상태 (폰이 로봇카와 연결한 상태) */
enum class LinkState(val id: String, val label: String) {
    OFF("off", "연결 안 됨"),
    CONNECTING("connecting", "연결 중"),
    CONNECTED("connected", "연결됨"),
    ERROR("error", "연결 끊김"),
    ;

    companion object {
        fun fromId(id: String): LinkState? = entries.firstOrNull { it.id == id }
    }
}

/**
 * 폰이 워치에 알려준 로봇카 상태. [message]는 로봇카가 보낸 지금 하는 일
 * @property carState 로봇카가 하는 일 상태(idle·moving 등). 옛 폰 앱이 보냈거나 모르면 null
 * @property carAtOwner 로봇카가 주인 앞이라 가져와·물어와 때 빛을 켜지 않는다 (차 `at_owner`, #297)
 */
data class WatchStatus(
    val state: LinkState,
    val carName: String?,
    val message: String,
    val carState: String? = null,
    val carAtOwner: Boolean = false,
)

/** 폰 화면에 보여줄 제스처 요약 (동작 모양 데이터는 워치에만 있다) */
data class GestureSummary(val id: String, val name: String, val command: CarCommand, val samples: Int)

/** 폰이 워치에 보내는 등록 조작 */
enum class RegAction(val id: String) {
    START("start"),
    RECORD("record"),
    SAVE("save"),
    CANCEL("cancel"),
    DELETE("delete"),
    ;

    companion object {
        fun fromId(id: String): RegAction? = entries.firstOrNull { it.id == id }
    }
}

data class RegRequest(
    val action: RegAction,
    val name: String? = null,
    val command: CarCommand? = null,
    val id: String? = null,
)

/** 제스처 등록 단계 (워치가 폰에 알려준다) */
enum class RegPhase(val id: String) {
    /** 시연을 기다리는 중 (폰에서 '시연'을 누르면 시작) */
    READY("ready"),
    COUNTDOWN("countdown"),
    RECORDING("recording"),
    ADDED("added"),
    FAILED("failed"),
    SAVED("saved"),
    CANCELLED("cancelled"),
    ;

    companion object {
        fun fromId(id: String): RegPhase? = entries.firstOrNull { it.id == id }
    }
}

data class RegState(
    val phase: RegPhase,
    val name: String = "",
    /** 지금까지 저장된 시연 수 */
    val count: Int = 0,
    /** COUNTDOWN일 때 남은 초 */
    val secondsLeft: Int = 0,
    val message: String = "",
    /** 등록 품질 몇 줄 ([RegQuality.summary], #291). 시연을 더했을 때·저장했을 때. 옛 워치 앱은 안 보냄 */
    val note: String = "",
) {
    val canSave: Boolean get() = count >= WatchLink.MIN_SAMPLES && phase != RegPhase.SAVED && phase != RegPhase.CANCELLED
    val busy: Boolean get() = phase == RegPhase.COUNTDOWN || phase == RegPhase.RECORDING
}

// ── 제스처 이름 후보 ──

/**
 * 제스처 이름 후보(워치·폰에서 글자 입력 없이 고른다) → 명령. [CarCommand] 하나마다 후보가 하나씩 있다(테스트가 확인).
 * 2026-12-15 사용자: 후보가 몇 개뿐이라 집으로·옆걸음·다른 물건 가져오기를 제스처로 못 만들었고, "내 제스처 1·2"는
 * 무슨 명령인지 이름만 봐서는 몰랐다. 그래서 모든 명령을 묶음으로 보이고 이름에 명령을 그대로 쓴다.
 * 예전에 "내 제스처 1·2"로 등록한 제스처는 이름만 남고 명령(앞으로·뒤로)은 그대로다.
 */
object GesturePresets {
    /** (묶음 이름, 그 묶음의 후보들). 화면은 이 순서로 묶어 보인다 */
    val GROUPS: List<Pair<String, List<Pair<String, CarCommand>>>> = listOf(
        "부르기·멈추기" to listOf(
            "부르기 (이리 와 손짓)" to CarCommand.APPROACH,
            "멈춰" to CarCommand.STOP,
            "집으로" to CarCommand.GO_HOME,
        ),
        "움직이기" to listOf(
            "앞으로" to CarCommand.FORWARD,
            "뒤로" to CarCommand.BACKWARD,
            "왼쪽으로 돌기" to CarCommand.TURN_LEFT,
            "오른쪽으로 돌기" to CarCommand.TURN_RIGHT,
            "왼쪽 옆걸음" to CarCommand.STRAFE_LEFT,
            "오른쪽 옆걸음" to CarCommand.STRAFE_RIGHT,
        ),
        "가져오기" to listOf(
            "리모컨 가져와" to CarCommand.GRAB_REMOTE,
            "휴대폰 가져와" to CarCommand.GRAB_PHONE,
            "약 가져와" to CarCommand.GRAB_MEDICINE,
            "안경 가져와" to CarCommand.GRAB_GLASSES,
            "컵 가져와" to CarCommand.GRAB_CUP,
        ),
        // 재롱잔치 (#252, 2026-12-15 사용자: 폰·워치 제스처 등록에서 재롱 1·2를 고를 수 있게)
        "재롱" to listOf(
            "재롱 1 (춤)" to CarCommand.SHOW_DANCE,
            "재롱 2 (춤)" to CarCommand.SHOW_DANCE2,
        ),
    )

    /** 모든 후보 (묶음 순서대로) */
    val ALL: List<Pair<String, CarCommand>> = GROUPS.flatMap { it.second }
}
