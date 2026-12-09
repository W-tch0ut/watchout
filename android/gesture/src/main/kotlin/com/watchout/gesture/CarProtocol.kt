// 폰 ↔ 로봇카 MQTT 메시지 규약 (#34): 토픽 이름, 명령·낙상 의심 JSON 만들기, 상태·결과·방송 읽기.
// 읽은 값(CarInfo·CarStatus·FallResult·FallSuspected)과 보낼 수 있는 명령 목록(CarCommand)도 여기 있다.
// Python 짝은 demo/protocol.py. 한쪽을 바꾸면 다른 쪽과 CLAUDE.md "명령 메시지 형식" 표도 같이 바꾼다.
package com.watchout.gesture

/**
 * 폰 ↔ 로봇카 메시지 규약 (#34, CLAUDE.md "명령 메시지 형식"). Python 쪽은 `demo/protocol.py`. **한쪽을 바꾸면 다른 쪽과 CLAUDE.md 표도 같이 바꾼다.**
 *
 * 통신은 MQTT를 쓴다. 로봇카(또는 데모 PC)가 브로커를 열고, 폰이 접속한다. 워치는 폰을 거친다.
 *
 * | 토픽 | 방향 | 내용 |
 * |---|---|---|
 * | `watchout/cars/{carId}/cmd` | 폰 → 차 | 명령 `{"cmd":"approach","target":"user","source":"gesture","gesture":"부르기","ts":...}` |
 * | `watchout/cars/{carId}/status` | 차 → 폰 | 상태 `{"state":"moving","msg":"사용자에게 가는 중"}` |
 * | `watchout/cars/{carId}/fall` | 폰 → 차 | 낙상 의심 `{"event":"fall_suspected","ts":...,"impact_g":3.1,"source":"sensor"}` |
 * | `watchout/cars/{carId}/fall/result` | 차 → 폰 | 확인 결과 `{"confirmed":true,"msg":"…","ts":낙상 시각,"impact_g":3.1,"moving":false,"photo_b64":"…"}` |
 * | `watchout/cars/{carId}/online` | 차 → 폰 | 차 프로그램이 살아 있나 `{"online":true}` / 유언 `{"online":false}` (retained, #126) |
 * | `watchout/cars/{carId}/ping/{clientId}` | 폰 → 폰 | 폰이 5초마다 자기한테 보내는 확인 편지 (QoS 0, #126) |
 *
 * 낙상 확인 결과(#78): 로봇카는 확인 결과와 응급 사진만 폰에 보낸다. 보호자 알림·문자는 **폰이** 보낸다(CLAUDE.md 팀 결정).
 * - `ts`·`impact_g`: 폰이 보낸 낙상 의심 값을 그대로 돌려준다. 폰은 자기가 보낸 낙상 의심과 맞는 결과만 받는다.
 * - `moving`, `photo_b64`(320×240 JPEG을 Base64로): **쓰러짐이 확정됐을 때만** 넣는다.
 * - 워치에는 사진을 빼고 [fallResultForWatch]로 보낸다.
 *
 * 로봇카 찾기: 차는 Wi-Fi에 1초마다 UDP 방송(포트 [DISCOVERY_PORT])으로 자기를 알린다.
 * `{"type":"watchout_car","id":"demo-car","name":"데모 로봇카","host":"192.168.0.34","port":1883}`
 */
object CarProtocol {
    // ── 상수 ──

    /** 로봇카가 자기를 알리는 UDP 방송 포트 (CLAUDE.md "차 찾기") */
    const val DISCOVERY_PORT = 47474
    const val DISCOVERY_TYPE = "watchout_car"

    /** "쿵!" 뒤 로봇카가 보러 오는 낙상 의심([fallSuspected])의 source (#45, [JoltDetector]) */
    const val SOURCE_CHECK = "check"

    /** 조이스틱 조종 명령 이름 (#205, [drive]) */
    const val DRIVE_CMD = "drive"

    /** 로봇카가 앞이 막혀 섰을 때의 상태 (조종 중에 받으면 "장애물 때문에 못 가요", #205) */
    const val STATE_STOPPED = "stopped"

    /** 로봇카가 하던 일이 없다고 보는 상태 (이때만 "보러 오기"를 보낸다). 상태를 모르면(빈 값) 한가하다고 본다 */
    private val FREE_STATES = setOf("", "idle", "stopped", "arrived", "not_found", "unknown")

    // ── 토픽 ──

    fun cmdTopic(carId: String) = "watchout/cars/$carId/cmd"
    fun statusTopic(carId: String) = "watchout/cars/$carId/status"
    fun fallTopic(carId: String) = "watchout/cars/$carId/fall"
    fun fallResultTopic(carId: String) = "watchout/cars/$carId/fall/result"

    /** 차 프로그램이 살아 있는지. 차가 retained로 붙여 두고, 죽으면 브로커가 유언으로 false를 붙인다 (#126) */
    fun onlineTopic(carId: String) = "watchout/cars/$carId/online"

    /** 폰이 자기한테 보내는 확인 편지 토픽. 폰마다 따로라서 다른 폰의 편지와 섞이지 않는다 (#126) */
    fun pingTopic(carId: String, clientId: String) = "watchout/cars/$carId/ping/$clientId"

    // ── 명령 (폰 → 차) ──

    /**
     * 명령 메시지. 앞부분은 음성 명령(#71 `RobotCommand`, CLAUDE.md 예시)과 같은 형식이다.
     * 예) `{"cmd":"grab","target":"phone"}`, `{"cmd":"turn","angle_deg":90}`
     * 뒤에 어디서 왔는지(source: gesture/button/voice/chat)·제스처 이름·시각을 덧붙인다. 로봇카는 모르는 필드는 무시한다.
     */
    fun command(cmd: CarCommand, source: String, gesture: String?, ts: Long): String =
        Json.obj(
            linkedMapOf<String, Any?>("cmd" to cmd.wireCmd).apply {
                putAll(cmd.args)
                put("source", source)
                put("gesture", gesture)
                put("ts", ts)
            },
        )

    /**
     * 조이스틱 조종 (#205): `{"cmd":"drive","vx":0.2,"vy":0.0,"wz":0.0,"source":"button","ts":…}`.
     * [vx] 앞 + m/s, [vy] 왼쪽 + m/s, [wz] 왼쪽(시계 반대) + rad/s.
     * 로봇카는 이 속도로 0.5초만 가므로, 폰은 손가락이 닿아 있는 동안 그보다 자주 다시 보내고 손을 떼면 stop을 보낸다.
     * 속도 상한은 로봇카가 다시 자른다(앞 0.3, 뒤·옆 0.15, 회전 1.0). 파이썬 `demo/protocol.py`의 `drive`와 같은 모양.
     */
    fun drive(vx: Double, vy: Double, wz: Double, source: String, ts: Long): String =
        Json.obj(linkedMapOf("cmd" to DRIVE_CMD, "vx" to vx, "vy" to vy, "wz" to wz, "source" to source, "ts" to ts))

    /**
     * 다른 곳(음성 명령 #71 `RobotCommand.toJson()`)에서 만든 명령에 어디서 왔는지와 시각을 덧붙인다.
     * `{"cmd":"stop"}` → `{"cmd":"stop","source":"voice","ts":…}`. 명령 형식이 아니면 그대로 돌려준다.
     */
    fun withSource(json: String, source: String, ts: Long): String {
        val m = runCatching { Json.parseFlat(json) }.getOrNull() ?: return json
        if (m["cmd"] !is String) return json
        return Json.obj(LinkedHashMap(m).apply { put("source", source); put("ts", ts) })
    }

    // ── 낙상 의심 (폰 → 차) ──

    /** "쿵!" 뒤 보러 오기인가 (source가 [SOURCE_CHECK]인 메시지) */
    fun isCheckIn(json: String): Boolean =
        runCatching { Json.parseFlat(json)["source"] == SOURCE_CHECK }.getOrDefault(false)

    fun fallSuspected(ts: Long, impactG: Float, source: String): String =
        Json.obj(
            linkedMapOf(
                "event" to "fall_suspected",
                "ts" to ts,
                "impact_g" to impactG,
                "source" to source,
            ),
        )

    /** 폰이 로봇카로 보낸 낙상 의심을 다시 읽는다 (폰이 "내가 보낸 것"을 기억하려고). 형식이 틀리면 null */
    fun parseFallSuspected(text: String): FallSuspected? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        if (m["event"] != "fall_suspected") return null
        val ts = (m["ts"] as? Number)?.toLong() ?: return null
        return FallSuspected(ts, (m["impact_g"] as? Number)?.toFloat() ?: 0f, m["source"] as? String ?: "")
    }

    // ── 낙상 확인 결과 (차 → 폰 → 워치) ──

    fun parseFallResult(text: String): FallResult? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        val confirmed = m["confirmed"] as? Boolean ?: return null
        return FallResult(
            confirmed = confirmed,
            message = m["msg"] as? String ?: "",
            ts = (m["ts"] as? Number)?.toLong(),
            impactG = (m["impact_g"] as? Number)?.toFloat(),
            moving = m["moving"] as? Boolean,
            photoB64 = (m["photo_b64"] as? String)?.takeIf { it.isNotEmpty() },
        )
    }

    /** 워치에 넘길 결과: 사진은 빼고(워치는 쓰지 않고, 메시지 크기 제한도 있다) 확인 여부·안내만 */
    fun fallResultForWatch(result: FallResult): String =
        Json.obj(linkedMapOf("confirmed" to result.confirmed, "msg" to result.message))

    // ── 로봇카 상태·살아 있음 (차 → 폰) ──

    fun parseStatus(text: String): CarStatus? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        return CarStatus(m["state"] as? String ?: "unknown", m["msg"] as? String ?: "")
    }

    /** 로봇카가 지금 한가한가 (status의 state 값으로) */
    fun isCarFree(state: String?): Boolean = (state ?: "") in FREE_STATES

    /** `{"online":true}` → true. 형식이 틀리면 null */
    fun parseOnline(text: String): Boolean? =
        runCatching { Json.parseFlat(text)["online"] as? Boolean }.getOrNull()

    // ── 로봇카 찾기 (UDP 방송) ──

    /** 방송 패킷을 읽는다. 우리 형식이 아니면 null */
    fun parseDiscovery(text: String): CarInfo? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        if (m["type"] != DISCOVERY_TYPE) return null
        val id = m["id"] as? String ?: return null
        val host = m["host"] as? String ?: return null
        val port = (m["port"] as? Number)?.toInt() ?: 1883
        return CarInfo(id, m["name"] as? String ?: id, host, port)
    }
}

// ── 메시지를 읽은 값 ──

data class CarInfo(val id: String, val name: String, val host: String, val port: Int) {
    val brokerUri: String get() = "tcp://$host:$port"

    /**
     * "같은 차"를 가리는 열쇠: id + 주소. id만 보면 같은 id로 켠 데모카 두 대(예: 두 PC의 `demo-car`)가
     * 하나로 합쳐져서, 폰이 어느 PC에 붙을지 운에 맡기게 된다 (#126, 2026-12-02 실제로 겪음).
     */
    val key: String get() = "$id@$host:$port"
}

data class CarStatus(val state: String, val message: String)

/**
 * 로봇카의 낙상 확인 결과 (#78).
 * @property ts 확인을 요청한 낙상 의심의 시각 (폰이 보낸 값을 돌려받는다)
 * @property moving 사진에서 본 움직임. 쓰러짐이 확정됐을 때만 있다
 * @property photoB64 응급 사진(JPEG, Base64). 쓰러짐이 확정됐을 때만 있다
 */
data class FallResult(
    val confirmed: Boolean,
    val message: String,
    val ts: Long? = null,
    val impactG: Float? = null,
    val moving: Boolean? = null,
    val photoB64: String? = null,
)

/**
 * 폰이 로봇카로 보낸 낙상 의심 (시각, 충격 세기).
 * @property source 어디서 감지했나: "sensor"(우리 워치 감지), "check"(쿵! 보러 오기, [CarProtocol.SOURCE_CHECK]),
 *   "samsung"(갤럭시 워치 기본 낙상 감지, #45), "test_button"(워치 시험 버튼), "phone_test"(폰 시험 버튼)
 */
data class FallSuspected(val ts: Long, val impactG: Float, val source: String = "")

// ── 명령 목록 (새 명령은 여기와 CarButtons, demo/protocol.py, CLAUDE.md 표에 같이 더한다) ──

/**
 * 로봇카(와 로봇팔)에 보낼 수 있는 명령. 제스처마다 하나를 연결한다.
 *
 * @property id 워치 안에서 쓰는 이름 (내 제스처 저장 파일에 들어간다. 바꾸면 저장된 제스처가 깨진다)
 * @property wireCmd 로봇카로 보내는 `cmd` 값 (음성 명령 #71과 같은 형식)
 * @property args `cmd`와 함께 보내는 값. 회전은 왼쪽 +, 오른쪽 -. 이동은 앞 +, 뒤 -
 */
enum class CarCommand(
    val id: String,
    val label: String,
    val wireCmd: String,
    val args: Map<String, Any> = emptyMap(),
) {
    APPROACH("approach", "이리 와 (다가오기)", "approach", mapOf("target" to "user")),
    STOP("stop", "멈춰", "stop"),
    FOLLOW("follow", "따라와", "follow", mapOf("target" to "user")),
    TURN_LEFT("turn_left", "왼쪽으로 돌기", "turn", mapOf("angle_deg" to 90)),
    TURN_RIGHT("turn_right", "오른쪽으로 돌기", "turn", mapOf("angle_deg" to -90)),
    FORWARD("forward", "앞으로", "move", mapOf("dist_cm" to 30)),
    BACKWARD("backward", "뒤로", "move", mapOf("dist_cm" to -30)),

    /** 제스처로만 보낸다 (펫 채팅·음성 명령 [com.watchout.command.RobotCommand]에는 없다) */
    GO_HOME("go_home", "제자리로", "go_home"),
    GRAB_PHONE("grab_phone", "로봇팔: 휴대폰 가져오기", "grab", mapOf("target" to "phone")),

    // ↓ 버튼 판([CarButtons])에서 모든 명령을 시킬 수 있게 더한 것 (#137). id는 새 이름이라 저장된 제스처와 겹치지 않는다
    /** 옆걸음은 카메라가 옆을 못 봐서 짧게 (차는 15cm까지만 받는다, CLAUDE.md "움직임 상한") */
    STRAFE_LEFT("strafe_left", "왼쪽 옆걸음", "strafe", mapOf("dist_cm" to 10)),
    STRAFE_RIGHT("strafe_right", "오른쪽 옆걸음", "strafe", mapOf("dist_cm" to -10)),
    GRAB_MEDICINE("grab_medicine", "로봇팔: 약 가져오기", "grab", mapOf("target" to "medicine")),
    GRAB_REMOTE("grab_remote", "로봇팔: 리모컨 가져오기", "grab", mapOf("target" to "remote")),
    GRAB_GLASSES("grab_glasses", "로봇팔: 안경 가져오기", "grab", mapOf("target" to "glasses")),
    GRAB_CUP("grab_cup", "로봇팔: 컵 가져오기", "grab", mapOf("target" to "cup")),
    ;

    companion object {
        fun fromId(id: String): CarCommand? = entries.firstOrNull { it.id == id }
    }
}
