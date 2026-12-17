// 로봇카 명령 메시지 하나의 모양 (#69, #113, #215, CLAUDE.md "명령 메시지 형식"). 폰·워치에서 로봇카로 가는 명령은 모두 이것이다.
// RobotCommand(명령 종류·값과 JSON), GrabTarget(가져올 물건 5개), ShowKind(재롱 종류), CommandSender(보내는 길),
// fromWire(서버 AI가 준 값을 정해진 명령·범위로 검사). 제스처·버튼에 붙이는 이름표 목록은 :gesture의 CarCommand(이 값을 하나씩 든다).
package com.watchout.command

/**
 * 로봇카 명령 메시지 하나 (#215: 명령 표현을 이것 하나로 모았다).
 *
 * 제스처·버튼(:gesture `CarCommand`가 이 값을 든다)으로 부르든, 말·채팅으로 부르든 로봇카는 **같은 메시지**를 받는다.
 * 그래서 로봇카는 명령이 어디서 왔는지 신경 쓸 필요가 없다. `source`·`ts` 같은 덧붙이는 정보는
 * `CarProtocol.command`가 붙인다.
 *
 * 형식은 #34(CLAUDE.md "명령 메시지 형식")가 기준이다. Python 짝은 `demo/protocol.py`.
 * ```
 * {"cmd":"stop"}
 * {"cmd":"approach","target":"user"}
 * {"cmd":"grab","target":"phone"}
 * {"cmd":"turn","angle_deg":90}     왼쪽 +, 오른쪽 -
 * {"cmd":"move","dist_cm":30}       앞 +, 뒤 -
 * {"cmd":"strafe","dist_cm":10}     옆걸음, 왼쪽 +
 * {"cmd":"go_home"}
 * {"cmd":"show","name":"dance"}   재롱잔치 (#252). name: dance(재롱 1) · dance2(재롱 2)
 * {"cmd":"go_home","fold_arm":true}   팔을 접은 뒤 집으로 (보호자 상황 종료, #275)
 * ```
 */
sealed interface RobotCommand {
    /** 로봇카로 보내는 `cmd` 값 */
    val wireCmd: String

    /** `cmd`와 함께 보내는 값 (넣은 순서대로 JSON에 들어간다). 값은 정해진 영문 글자·정수·참거짓뿐이다 */
    val args: Map<String, Any> get() = emptyMap()

    /** 화면·채팅에 보일 짧은 이름 ("이리 와", "휴대폰 가져오기" 등) */
    val label: String

    /** 로봇카로 보낼 JSON 한 줄 (`cmd` + [args]). 값이 모두 정해진 영문·정수라 따로 이스케이프할 글자가 없다 */
    fun toJson(): String = (linkedMapOf<String, Any>("cmd" to wireCmd) + args).entries.joinToString(",", "{", "}") { (k, v) ->
        "\"$k\":" + if (v is String) "\"$v\"" else v.toString()
    }

    /** 멈춰. 어떤 명령보다 먼저 처리한다. */
    data object Stop : RobotCommand {
        override val wireCmd = "stop"
        override val label = "멈춰"
    }

    /** 사용자에게 다가오기 ("이리 와") */
    data object Approach : RobotCommand {
        override val wireCmd = "approach"
        override val args: Map<String, Any> = mapOf("target" to USER)
        override val label = "이리 와"
    }

    /** 물건 가져오기 ("휴대폰 가져다줘") */
    data class Grab(val target: GrabTarget) : RobotCommand {
        override val wireCmd = "grab"
        override val args: Map<String, Any> get() = mapOf("target" to target.id)
        override val label get() = "${target.label} 가져오기"
    }

    /** 제자리 회전. [angleDeg]가 양수면 왼쪽(반시계), 음수면 오른쪽(시계). */
    data class Turn(val angleDeg: Int) : RobotCommand {
        override val wireCmd = "turn"
        override val args: Map<String, Any> get() = mapOf("angle_deg" to angleDeg)
        override val label get() = when {
            angleDeg >= 180 || angleDeg <= -180 -> "뒤로 돌기"
            angleDeg > 0 -> "왼쪽으로 돌기"
            else -> "오른쪽으로 돌기"
        }
    }

    /** 앞뒤 이동. [distCm]가 양수면 앞으로, 음수면 뒤로. */
    data class Move(val distCm: Int) : RobotCommand {
        override val wireCmd = "move"
        override val args: Map<String, Any> get() = mapOf("dist_cm" to distCm)
        override val label get() = if (distCm > 0) "앞으로 ${distCm}cm" else "뒤로 ${-distCm}cm"
    }

    /** 옆걸음 (#122). [distCm]가 양수면 왼쪽, 음수면 오른쪽. 카메라가 옆을 못 봐서 차는 15cm까지만 받는다 */
    data class Strafe(val distCm: Int) : RobotCommand {
        override val wireCmd = "strafe"
        override val args: Map<String, Any> get() = mapOf("dist_cm" to distCm)
        override val label get() = if (distCm > 0) "왼쪽 옆걸음 ${distCm}cm" else "오른쪽 옆걸음 ${-distCm}cm"
    }

    /** 집(충전 자리)으로 돌아가기 */
    data object GoHome : RobotCommand {
        override val wireCmd = "go_home"
        override val label = "제자리로"
    }

    /** 재롱잔치 (#252). 차는 제자리 돌기·옆걸음과 팔 흔들기만 하고, 하는 동안 멈춤만 받는다 */
    data class Show(val kind: ShowKind) : RobotCommand {
        override val wireCmd = "show"
        override val args: Map<String, Any> get() = mapOf("name" to kind.id)
        override val label get() = kind.label
    }

    /**
     * 🐶 물어와 (2026-12-15 사용자 결정, #325): 인형 물어오기 놀이. 물건을 묻지 않는다.
     * 차 쪽 물어와 도구는 `grab`이면 무엇이든 신호로 받으므로 `target`은 버튼과 같은 `remote`이고,
     * `game:"fetch"`가 폰·워치 기록에서 "리모컨 가져오기"와 가르는 꼬리표다 (`CarProtocol.fetchGame`과 같은 모양).
     */
    data object FetchGame : RobotCommand {
        override val wireCmd = "grab"
        override val args: Map<String, Any> = mapOf("target" to GrabTarget.REMOTE.id, GAME_KEY to GAME_FETCH)
        override val label = "물어와"
    }

    /**
     * 팔을 접은 뒤 집으로 (#275, 보호자 [상황 종료]·[직접 신고]). 차는 팔이 접혔다는 답을 받은 뒤에만 출발하고,
     * 못 접으면 가지 않는다. `fold_arm`을 모르는 옛 차는 그냥 집으로 간다(모르는 필드는 무시).
     * 버튼·채팅 명령이 아니라서 [fromWire]로는 만들지 않는다
     */
    data object GoHomeFoldArm : RobotCommand {
        override val wireCmd = "go_home"
        override val args: Map<String, Any> = mapOf("fold_arm" to true)
        override val label = "팔 접고 제자리로"
    }

    companion object {
        /** approach·follow의 대상. 지금은 사용자 한 명뿐이다. */
        const val USER = "user"

        /** 물어와 꼬리표 (`CarProtocol.GAME_KEY`·`GAME_FETCH`와 같은 값) */
        const val GAME_KEY = "game"
        const val GAME_FETCH = "fetch"
    }
}

// ── 가져올 물건 ──

/**
 * 로봇팔로 가져올 수 있는 물건.
 *
 * @property id 명령 메시지에 들어가는 영문 이름 (로봇팔 팀의 물건 찾기와 맞춘다)
 * @property label 화면에 보여줄 한국어 이름
 * @property words 말에서 이 물건을 찾을 때 쓰는 낱말
 */
enum class GrabTarget(val id: String, val label: String, val words: List<String>) {
    PHONE("phone", "휴대폰", listOf("휴대폰", "핸드폰", "스마트폰", "전화기", "폰")),
    MEDICINE("medicine", "약", listOf("약통", "약봉지", "약")),
    REMOTE("remote", "리모컨", listOf("리모컨", "리모콘")),
    GLASSES("glasses", "안경", listOf("안경")),
    CUP("cup", "컵", listOf("컵", "물컵")),
}

// ── 재롱 종류 ──

/**
 * 재롱잔치 종류 (#252). [id]는 명령 메시지의 `name` 값이다 (`demo/protocol.py` SHOW_NAMES와 같다).
 */
enum class ShowKind(val id: String, val label: String) {
    /** 재롱 1: 실룩·휙 돌아보기·도리도리 → 팔 춤 → 꾸벅 인사 → 팔 접기 (약 23초) */
    DANCE("dance", "재롱 1"),

    /**
     * 재롱 2: 빙글 한 바퀴·실룩 → 팔 춤 → 꾸벅 인사 → 팔 접기 (약 25초). 예전 묘기(trick, 차가 무작위로
     * 고름)는 시연 때 뭐가 나올지 몰라 정해진 두 번째 춤으로 바꿨다 (2026-12-15 사용자 결정)
     */
    DANCE2("dance2", "재롱 2"),
}

// ── 보내는 길 ──

/**
 * 명령을 로봇카로 보내는 길.
 *
 * 워치 음성 명령은 폰을 거쳐 로봇카로 보내는 구현(wear `PhoneCommandSender`, MQTT는 폰이 맡음 #42)을 쓴다.
 * 보내는 방법이 바뀌어도 구현만 바꿔 끼우면 되고, 해석기·화면 코드는 바꿀 필요가 없다.
 */
fun interface CommandSender {
    fun send(command: RobotCommand)
}

// ── 서버 AI가 준 값 검사 ──

/** 서버 AI가 준 명령의 최대 범위 (firebase/functions/petChat.js의 MAX_ANGLE·MAX_DIST_CM과 같은 값) */
private const val MAX_ANGLE = 180
private const val MAX_DIST_CM = 100

/** 옆걸음 최대 거리 (차가 받는 상한, CLAUDE.md "움직임 상한") */
private const val MAX_STRAFE_CM = 15

/**
 * 로봇카 메시지 모양의 값({"cmd":"grab","target":"phone"} 등) → [RobotCommand].
 * 서버 AI가 준 값을 그대로 믿지 않으려고 쓴다. 정해진 명령·물건이 아니거나 숫자가 이상하면 null.
 * 폰이 워치에서 온 명령을 기록에 보일 이름으로 바꿀 때도 쓴다.
 */
fun RobotCommand.Companion.fromWire(values: Map<String, Any?>): RobotCommand? {
    fun int(key: String): Int? = (values[key] as? Number)?.toDouble()?.takeIf { it.isFinite() }?.let { Math.round(it).toInt() }
    return when (values["cmd"]) {
        "stop" -> RobotCommand.Stop
        "approach" -> RobotCommand.Approach
        // 따라와(follow)는 앱에서 뺐다(2026-12-15 사용자 결정). 차에서는 다가가기와 똑같이 움직여서 이리 와로 읽는다
        "follow" -> RobotCommand.Approach
        // 물어와(game:"fetch")는 리모컨 가져오기가 아니다 (#325)
        "grab" -> if (values[RobotCommand.GAME_KEY] == RobotCommand.GAME_FETCH) RobotCommand.FetchGame else GrabTarget.entries.firstOrNull { it.id == values["target"] }?.let { RobotCommand.Grab(it) }
        "turn" -> int("angle_deg")?.takeIf { it != 0 }?.let { RobotCommand.Turn(it.coerceIn(-MAX_ANGLE, MAX_ANGLE)) }
        "move" -> int("dist_cm")?.takeIf { it != 0 }?.let { RobotCommand.Move(it.coerceIn(-MAX_DIST_CM, MAX_DIST_CM)) }
        "strafe" -> int("dist_cm")?.takeIf { it != 0 }?.let { RobotCommand.Strafe(it.coerceIn(-MAX_STRAFE_CM, MAX_STRAFE_CM)) }
        "go_home" -> RobotCommand.GoHome
        // name이 없으면 춤 (차와 같은 규칙), 모르는 이름이면 버린다
        "show" -> (values["name"] ?: ShowKind.DANCE.id).let { n -> ShowKind.entries.firstOrNull { it.id == n } }?.let { RobotCommand.Show(it) }
        else -> null
    }
}
