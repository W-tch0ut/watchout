// 폰 ↔ 로봇카 MQTT 메시지 규약 (#34): 토픽 이름, 명령·낙상 의심 JSON 만들기, 상태·결과·방송 읽기.
// 읽은 값(CarInfo·CarStatus·FallResult·FallSuspected)과 보낼 수 있는 명령 목록(CarCommand)도 여기 있다.
// Python 짝은 demo/protocol.py. 한쪽을 바꾸면 다른 쪽과 CLAUDE.md "명령 메시지 형식" 표도 같이 바꾼다.
package com.watchout.gesture

import com.watchout.command.GrabTarget
import com.watchout.command.RobotCommand
import com.watchout.command.ShowKind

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
 * | `watchout/cars/{carId}/fall/result` | 차 → 폰 | 확인 결과 `{"confirmed":true,"msg":"…","ts":낙상 시각,"impact_g":3.1,"moving":false,"photo_b64":"…"}`. 카메라로 판단하지 못했으면 `"checked":false` (#257) |
 * | `watchout/cars/{carId}/online` | 차 → 폰 | 차 프로그램이 살아 있나 `{"online":true}` / 유언 `{"online":false}` (retained, #126) |
 * | `watchout/cars/{carId}/at_owner` | 차 → 폰 | 주인 앞인가 `{"at_owner":true}` (retained, 바뀔 때만, #297) → 가져와·물어와 빛 생략 |
 * | `watchout/cars/{carId}/ping/{clientId}` | 폰 → 폰 | 폰이 1초마다 자기한테 보내는 확인 편지 (QoS 0, #126, 간격은 `every_ms`) |
 * | `watchout/cars/{carId}/video/auth` | 폰 → 차 | 출동 영상·실시간 영상을 서버에 올릴 토큰 ([videoAuth], #200) |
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

    // ── source: 명령·낙상 의심이 어디서 왔나 (CLAUDE.md "명령 메시지 형식", #215) ──
    // 로봇카·폰은 이 값으로 기록·문자 문구를 고른다. Kotlin에서는 글자를 직접 쓰지 말고 이 상수를 쓴다.

    /** 명령: 워치 "내 제스처" */
    const val SOURCE_GESTURE = "gesture"

    /** 명령: 폰·워치 버튼 ([CarButtons]) */
    const val SOURCE_BUTTON = "button"

    /** 명령: 워치 누른 채 말하기 (#69) */
    const val SOURCE_VOICE = "voice"

    /** 명령: 펫 채팅 (#113) */
    const val SOURCE_CHAT = "chat"

    /** 명령: 로봇팔이 부탁한 이동 (#122, 차 쪽에서만 씀) */
    const val SOURCE_ARM = "arm"

    /**
     * 명령: 보호자 (#205 조이스틱, #275 상황 종료·직접 신고). 🛑 강제 정지 뒤에는 차가 따르지 않는다.
     * 조이스틱은 차가 Firebase에서 직접 받고, 상황 종료는 환자 폰이 보호자 대신 보낸다
     */
    const val SOURCE_GUARDIAN = "guardian"

    /** 낙상 의심: 워치 낙상 감지 ([FallDetector]) → "괜찮으세요?" 10초 뒤 */
    const val SOURCE_SENSOR = "sensor"

    /** 낙상 의심: "쿵!" 뒤 로봇카가 묻지 않고 보러 옴 (#45, [JoltDetector]·학습 모델·손목 돌려 괜찮아요·갤럭시 감지 즉시) */
    const val SOURCE_CHECK = "check"

    /** 낙상 의심: 갤럭시 워치 기본 낙상 감지에 응답 없음 (#45, [SamsungFallWatcher]) */
    const val SOURCE_SAMSUNG = "samsung"

    /** 낙상 의심: 워치 개발자 모드 "낙상 테스트" 버튼 */
    const val SOURCE_TEST_BUTTON = "test_button"

    /** 낙상 의심: 폰 개발자 모드 시험 버튼 */
    const val SOURCE_PHONE_TEST = "phone_test"

    /** 조이스틱 조종 명령 이름 (#205, [drive]) */
    const val DRIVE_CMD = "drive"

    /** 로봇카가 앞이 막혀 섰을 때의 상태 (조종 중에 받으면 "장애물 때문에 못 가요", #205) */
    const val STATE_STOPPED = "stopped"

    /** 🔁 다시 하기 (#269): 로봇카가 멈춘 일을 처음부터 다시. 다시 할 수 없으면 차가 status(`retry:false`)로 답한다 */
    const val RETRY_CMD = "retry"

    /**
     * 로봇카가 멈춘 까닭(`status`의 `reason`, #269) → 화면에 붙이는 짧은 글자.
     * 초안 이름이라 차 쪽과 맞춘다(`demo/protocol.py` STOP_REASONS). 모르는 이름이면 null → 차가 보낸 msg만 보여 준다.
     */
    fun stopReasonLabel(reason: String?): String? = when (reason) {
        "obstacle" -> "장애물"
        "link_lost" -> "연결 끊김"
        "timeout" -> "시간 초과"
        "lost_person" -> "사람을 놓침"
        "beacon_not_found" -> "빛을 못 찾음"
        "lost_object" -> "물건을 놓침"
        "out_of_reach" -> "팔이 안 닿음"
        "marker_not_found" -> "집 마커를 놓침"
        "sensor_unavailable" -> "센서를 못 씀"
        "arm_no_reply" -> "팔 응답 없음"
        "grab_failed" -> "못 잡음"
        "stop_unconfirmed" -> "팔 멈춤 확인 안 됨"
        "estop" -> "강제 정지"
        "fall_check" -> "낙상 확인 중"
        "wheel_stuck" -> "바퀴 막힘"
        else -> null
    }

    /**
     * 🔁 다시 하기는 멈춘 뒤 이만큼만 (#269). 카드도 이만큼 뒤 닫는다.
     * 차(`demo/protocol.py` `RETRY_VALID_S`)도 이보다 늦게 온 retry는 받지 않는다
     */
    const val RETRY_VALID_MS = 60_000L

    /** 로봇카가 하던 일이 없다고 보는 상태 (이때만 "보러 오기"를 보낸다). 상태를 모르면(빈 값) 한가하다고 본다 */
    private val FREE_STATES = setOf("", "idle", "stopped", "arrived", "not_found", "unknown")

    // ── 토픽 ──

    fun cmdTopic(carId: String) = "watchout/cars/$carId/cmd"
    fun statusTopic(carId: String) = "watchout/cars/$carId/status"
    fun fallTopic(carId: String) = "watchout/cars/$carId/fall"
    fun fallResultTopic(carId: String) = "watchout/cars/$carId/fall/result"

    /** 차 프로그램이 살아 있는지. 차가 retained로 붙여 두고, 죽으면 브로커가 유언으로 false를 붙인다 (#126) */
    fun onlineTopic(carId: String) = "watchout/cars/$carId/online"

    /**
     * 로봇카가 주인 앞인지 (#297). 차가 바뀔 때마다 retained로 붙여 둔다: `{"at_owner":true}`.
     * 이리 와로 주인 앞에 선 자리에서 거의 안 움직였으면 true (`car/owner_call.py` `still_at_owner`).
     * 폰·워치는 true면 가져와·물어와(`grab`) 때 빛 신호를 켜지 않는다 (`demo/protocol.py` `at_owner_topic`과 같아야 함).
     */
    fun atOwnerTopic(carId: String) = "watchout/cars/$carId/at_owner"

    /** 폰이 자기한테 보내는 확인 편지 토픽. 폰마다 따로라서 다른 폰의 편지와 섞이지 않는다 (#126) */
    fun pingTopic(carId: String, clientId: String) = "watchout/cars/$carId/ping/$clientId"

    /** 확인 편지: `{"ts":…,"every_ms":1000}`. 차는 every_ms로 몇 초 기다릴지 정한다 (`demo/protocol.py` parse_ping_every_s) */
    fun ping(ts: Long, everyMs: Long): String = """{"ts":$ts,"every_ms":$everyMs}"""

    /** 쓰러짐 확정 뒤 환자 폰이 차에 영상 올리기 토큰을 넘기는 토픽 (#200, docs/guardian-video.md). retained 아님 */
    fun videoAuthTopic(carId: String) = "watchout/cars/$carId/video/auth"

    /**
     * 로봇카 소리 안내 켜기·끄기 + 소리 크기 (앱 🔊/🔇). 폰이 retained로 붙여 둔다: `{"on":true,"volume":50}`.
     * `volume`은 차가 낼 수 있는 가장 큰 소리(스피커 보호 상한 `MAX_VOLUME` 0.8배)의 몇 %인지 0~100이다 (#254).
     * 크기가 없으면(옛 폰 앱) 차는 지금 크기를 그대로 둔다 (`demo/protocol.py` `parse_speaker_volume`).
     */
    fun speakerTopic(carId: String) = "watchout/cars/$carId/speaker"

    /**
     * 차 배터리 `{"mv":7820,"percent":64}` (차 → OLED, 10초마다, QoS 0).
     * 폰은 아직 쓰지 않는다 (`demo/protocol.py` `battery_topic`과 같아야 함).
     */
    fun batteryTopic(carId: String) = "watchout/cars/$carId/battery"

    fun speaker(on: Boolean, volume: Int? = null): String =
        if (volume == null) """{"on":$on}""" else """{"on":$on,"volume":${volume.coerceIn(0, 100)}}"""

    /**
     * 앱 소리 크기 (%, #254): 폰 소리 창 막대로 [SPEAKER_VOLUME_MIN]~[SPEAKER_VOLUME_MAX]를 [SPEAKER_VOLUME_STEP]씩.
     * 50% = 0.4배로 지금 차 소리 안내(`--volume 0.4`)와 같아 처음 값으로 쓴다(재롱 음악은 50% 이상에서 최대). 0%는 "켜져 있는데 안 들림"이 돼 헷갈리므로
     * 앱에서는 고르지 않는다(끄려면 스위치). 차는 0~100 어느 값이든 받는다.
     */
    const val SPEAKER_VOLUME_DEFAULT = 50
    const val SPEAKER_VOLUME_MIN = 5
    const val SPEAKER_VOLUME_MAX = 100
    const val SPEAKER_VOLUME_STEP = 5

    /** 아무 값 → 앱이 쓰는 칸(5% 단위, 5~100)으로 맞춘다 */
    fun speakerVolumeStep(volume: Int): Int {
        val stepped = Math.round(volume / SPEAKER_VOLUME_STEP.toDouble()).toInt() * SPEAKER_VOLUME_STEP
        return stepped.coerceIn(SPEAKER_VOLUME_MIN, SPEAKER_VOLUME_MAX)
    }

    /** 차 → 팔 명령 토픽. 폰은 🛑 강제 정지 때만 팔에 직접 멈춤을 보낸다 (차 노드가 멈춰 있어도 팔은 서게) */
    fun armCmdTopic(carId: String) = "watchout/cars/$carId/arm/cmd"

    /** 팔 멈춤 (`arm/arm_service.py`는 stop을 누가 보내도 가장 먼저 받는다) */
    const val ARM_STOP = """{"cmd":"stop"}"""

    /**
     * 🛑 강제 정지: `{"cmd":"stop","emergency":true,...}`. 무엇을 하든 멈추고, 팔에도 멈춤을 보내고,
     * 사람이 새로 시킬 때까지 팔의 이동 부탁·자동 집 복귀를 받지 않는다.
     * `emergency`를 모르는 차도 그냥 stop으로 멈춘다. 파이썬 `demo/protocol.py`의 `emergency_stop`과 같은 모양.
     */
    fun emergencyStop(source: String, ts: Long): String =
        Json.obj(linkedMapOf("cmd" to "stop", "emergency" to true, "source" to source, "gesture" to null, "ts" to ts))

    // ── 명령 (폰 → 차) ──

    /**
     * 명령 메시지. 앞부분은 [RobotCommand.toJson]과 같은 모양이다 (명령 표현은 그것 하나, #215).
     * 예) `{"cmd":"grab","target":"phone"}`, `{"cmd":"turn","angle_deg":90}`
     * 뒤에 어디서 왔는지(`source`: [SOURCE_GESTURE]·[SOURCE_BUTTON]·[SOURCE_VOICE]·[SOURCE_CHAT])·제스처 이름·시각을 덧붙인다.
     * 로봇카는 모르는 필드는 무시한다.
     */
    fun command(robot: RobotCommand, source: String, gesture: String?, ts: Long): String =
        Json.obj(
            linkedMapOf<String, Any?>("cmd" to robot.wireCmd).apply {
                putAll(robot.args)
                put("source", source)
                put("gesture", gesture)
                put("ts", ts)
            },
        )

    /**
     * 🐶 물어와 (2026-12-15 사용자 결정): `{"cmd":"grab","target":"remote",...,"game":"fetch"}`.
     * 차 쪽 물어와 도구(`fetch_run.py --wait-signal`)는 `grab`이면 무엇이든 신호로 받는다. `game`은 폰·워치 기록에서
     * "리모컨 가져와"와 가르는 꼬리표이고, 모르는 필드라 차는 무시한다(#34 규칙).
     */
    fun fetchGame(source: String, ts: Long): String =
        Json.obj(
            linkedMapOf<String, Any?>("cmd" to CarCommand.GRAB_REMOTE.robot.wireCmd).apply {
                putAll(CarCommand.GRAB_REMOTE.robot.args)
                put("source", source)
                put("gesture", null)
                put("ts", ts)
                put(GAME_KEY, GAME_FETCH)
            },
        )

    /** [fetchGame]으로 만든 명령인가 */
    fun isFetchGame(commandJson: String): Boolean =
        runCatching { Json.parseFlat(commandJson)[GAME_KEY] == GAME_FETCH }.getOrDefault(false)

    private const val GAME_KEY = RobotCommand.GAME_KEY
    private const val GAME_FETCH = RobotCommand.GAME_FETCH

    /** 이름표 붙은 명령(제스처·버튼)도 같은 모양으로 보낸다 */
    fun command(cmd: CarCommand, source: String, gesture: String?, ts: Long): String = command(cmd.robot, source, gesture, ts)

    /**
     * 조이스틱 조종 (#205): `{"cmd":"drive","vx":0.2,"vy":0.0,"wz":0.0,"source":"button","ts":…}`.
     * [vx] 앞 + m/s, [vy] 왼쪽 + m/s, [wz] 왼쪽(시계 반대) + rad/s.
     * 로봇카는 이 속도로 0.5초만 가므로, 폰은 손가락이 닿아 있는 동안 그보다 자주 다시 보내고 손을 떼면 stop을 보낸다.
     * 속도 상한은 로봇카가 다시 자른다(앞 0.3, 뒤·옆 0.15, 회전 1.0). 파이썬 `demo/protocol.py`의 `drive`와 같은 모양.
     */
    fun drive(vx: Double, vy: Double, wz: Double, source: String, ts: Long): String =
        Json.obj(linkedMapOf("cmd" to DRIVE_CMD, "vx" to vx, "vy" to vy, "wz" to wz, "source" to source, "ts" to ts))

    /** 🔁 다시 하기 (#269): `{"cmd":"retry","source":"button","ts":…}`. 파이썬 `demo/protocol.py`의 `retry`와 같은 모양 */
    fun retry(source: String, ts: Long): String =
        Json.obj(linkedMapOf("cmd" to RETRY_CMD, "source" to source, "ts" to ts))

    /**
     * 이미 JSON으로 만든 명령(`RobotCommand.toJson()`)에 어디서 왔는지와 시각을 덧붙인다.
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
        // 없으면 판단한 것으로 본다 (옛 로봇카). 판단하지 못했으면 확정일 수 없다 (#257)
        val checked = m["checked"] as? Boolean ?: true
        return FallResult(
            confirmed = confirmed && checked,
            checked = checked,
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

    // ── 영상 올리기 토큰 (폰 → 차, #200) ──

    /**
     * 차가 그 환자·그 알림 칸에만 영상을 올릴 수 있게 넘기는 값 (docs/guardian-video.md).
     * `{"token":…,"api_key":…,"bucket":…,"db_url":…,"patient":…,"alert":…,"ts":낙상 의심 ts}`
     * [token]은 서버 함수 carVideoToken이 만든 짧게 쓰는 토큰이다. 로그·기록에 남기지 않는다.
     * [apiKey]·[bucket]·[dbUrl]은 앱의 Firebase 설정 값(비밀이 아님). 차 코드에 적지 않으려고 같이 보낸다.
     */
    fun videoAuth(
        token: String,
        apiKey: String,
        bucket: String,
        dbUrl: String,
        patient: String,
        alert: String,
        ts: Long,
    ): String =
        Json.obj(
            linkedMapOf(
                "token" to token,
                "api_key" to apiKey,
                "bucket" to bucket,
                "db_url" to dbUrl,
                "patient" to patient,
                "alert" to alert,
                "ts" to ts,
            ),
        )

    // ── 로봇카 상태·살아 있음 (차 → 폰) ──

    /**
     * `{"state":"stopped","msg":"…","reason":"obstacle","retry":true}`. `reason`·`retry`(#269)는 없어도 된다(옛 차).
     * 값이 이상하면(글자가 아님 등) 없는 것으로 본다.
     */
    fun parseStatus(text: String): CarStatus? {
        val m = runCatching { Json.parseFlat(text) }.getOrNull() ?: return null
        return CarStatus(
            state = m["state"] as? String ?: "unknown",
            message = m["msg"] as? String ?: "",
            reason = (m["reason"] as? String)?.takeIf { it.isNotBlank() },
            retry = m["retry"] as? Boolean,
            id = (m["id"] as? String)?.takeIf { it.isNotBlank() },
        )
    }

    /** 로봇카가 지금 한가한가 (status의 state 값으로) */
    fun isCarFree(state: String?): Boolean = (state ?: "") in FREE_STATES

    /** `{"online":true}` → true. 형식이 틀리면 null */
    fun parseOnline(text: String): Boolean? =
        runCatching { Json.parseFlat(text)["online"] as? Boolean }.getOrNull()

    /** `{"at_owner":true}` → true. 형식이 틀리면 null (#297) */
    fun parseAtOwner(text: String): Boolean? =
        runCatching { Json.parseFlat(text)["at_owner"] as? Boolean }.getOrNull()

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

/**
 * 로봇카 상태 (`status`).
 * @property reason 하던 일을 멈춘 까닭 (#269, 예: `obstacle`). 없으면 null
 * @property retry 🔁 다시 하기를 할 수 있나 (#269). 차가 보내지 않았으면 null
 */
data class CarStatus(
    val state: String,
    val message: String,
    val reason: String? = null,
    val retry: Boolean? = null,
    /** 이 답이 어느 명령의 답인가 (명령에 `id`가 있었으면 같은 값, #122). 물어와 끝을 알아보는 데 쓴다 (#325) */
    val id: String? = null,
)

/**
 * 로봇카의 낙상 확인 결과 (#78).
 * @property ts 확인을 요청한 낙상 의심의 시각 (폰이 보낸 값을 돌려받는다)
 * @property moving 사진에서 본 움직임. 쓰러짐이 확정됐을 때만 있다
 * @property photoB64 응급 사진(JPEG, Base64). 쓰러짐이 확정됐을 때만 있다
 * @property checked 로봇카가 카메라로 판단을 했나. false면 "쓰러짐 아님"이 아니라 "모름"이다
 *   (비전이 아직 없음·확인하다 오류, #257). 폰은 이것을 로봇카가 못 간 낙상 의심(#224)처럼 보호자에게 알린다
 */
data class FallResult(
    val confirmed: Boolean,
    val message: String,
    val ts: Long? = null,
    val impactG: Float? = null,
    val moving: Boolean? = null,
    val photoB64: String? = null,
    val checked: Boolean = true,
)

/**
 * 폰이 로봇카로 보낸 낙상 의심 (시각, 충격 세기).
 * @property source 어디서 감지했나: [CarProtocol.SOURCE_SENSOR](우리 워치 감지), [CarProtocol.SOURCE_CHECK](쿵! 보러 오기),
 *   [CarProtocol.SOURCE_SAMSUNG](갤럭시 워치 기본 낙상 감지, #45), [CarProtocol.SOURCE_TEST_BUTTON](워치 시험 버튼),
 *   [CarProtocol.SOURCE_PHONE_TEST](폰 시험 버튼)
 */
data class FallSuspected(val ts: Long, val impactG: Float, val source: String = "")

// ── 명령 목록 (새 명령은 RobotCommand, 여기, CarButtons, demo/protocol.py, CLAUDE.md 표에 같이 더한다) ──

/**
 * 이름표 붙은 로봇카 명령 (제스처·버튼에 하나씩 연결한다). 실제로 보내는 값은 [robot] 하나다 (#215).
 * 말·채팅은 이름표 없이 [RobotCommand]를 바로 쓴다 (뒤로 180° 돌기처럼 값이 자유롭다).
 *
 * @property id 워치 안에서 쓰는 이름 (내 제스처 저장 파일에 들어간다. 바꾸면 저장된 제스처가 깨진다)
 * @property label 화면에 보일 긴 이름
 * @property robot 로봇카로 보내는 명령 (`cmd`와 값). 회전은 왼쪽 +, 오른쪽 -. 이동은 앞 +, 뒤 -
 */
enum class CarCommand(
    val id: String,
    val label: String,
    val robot: RobotCommand,
) {
    APPROACH("approach", "이리 와 (다가오기)", RobotCommand.Approach),
    STOP("stop", "멈춰", RobotCommand.Stop),
    TURN_LEFT("turn_left", "왼쪽으로 돌기", RobotCommand.Turn(90)),
    TURN_RIGHT("turn_right", "오른쪽으로 돌기", RobotCommand.Turn(-90)),
    FORWARD("forward", "앞으로", RobotCommand.Move(30)),
    BACKWARD("backward", "뒤로", RobotCommand.Move(-30)),
    GO_HOME("go_home", "제자리로", RobotCommand.GoHome),
    GRAB_PHONE("grab_phone", "로봇팔: 휴대폰 가져오기", RobotCommand.Grab(GrabTarget.PHONE)),

    // ↓ 버튼 판([CarButtons])에서 모든 명령을 시킬 수 있게 더한 것 (#137). id는 새 이름이라 저장된 제스처와 겹치지 않는다
    /** 옆걸음은 카메라가 옆을 못 봐서 짧게 (차는 15cm까지만 받는다, CLAUDE.md "움직임 상한") */
    STRAFE_LEFT("strafe_left", "왼쪽 옆걸음", RobotCommand.Strafe(10)),
    STRAFE_RIGHT("strafe_right", "오른쪽 옆걸음", RobotCommand.Strafe(-10)),
    GRAB_MEDICINE("grab_medicine", "로봇팔: 약 가져오기", RobotCommand.Grab(GrabTarget.MEDICINE)),
    GRAB_REMOTE("grab_remote", "로봇팔: 리모컨 가져오기", RobotCommand.Grab(GrabTarget.REMOTE)),
    GRAB_GLASSES("grab_glasses", "로봇팔: 안경 가져오기", RobotCommand.Grab(GrabTarget.GLASSES)),
    GRAB_CUP("grab_cup", "로봇팔: 컵 가져오기", RobotCommand.Grab(GrabTarget.CUP)),

    // ↓ 재롱잔치 (#252). 내 제스처에도 고를 수 있다
    SHOW_DANCE("show_dance", "재롱 1", RobotCommand.Show(ShowKind.DANCE)),
    SHOW_DANCE2("show_dance2", "재롱 2", RobotCommand.Show(ShowKind.DANCE2)),
    ;

    /** 로봇카로 보내는 `cmd` 값 */
    val wireCmd: String get() = robot.wireCmd

    /** `cmd`와 함께 보내는 값 */
    val args: Map<String, Any> get() = robot.args

    companion object {
        /**
         * 저장된 id → 이름표. 따라와(`follow`)는 앱에서 뺐다(2026-12-15 사용자 결정). 예전에 "따라와"로 등록한 제스처는
         * 지우지 않고 이리 와([APPROACH])로 읽는다 (차에서도 다가가기와 똑같이 움직였다)
         */
        fun fromId(id: String): CarCommand? =
            if (id == LEGACY_FOLLOW_ID) APPROACH else entries.firstOrNull { it.id == id }

        /** 없앤 따라와 명령의 예전 id */
        const val LEGACY_FOLLOW_ID = "follow"

        /** 이 명령에 붙은 이름표. 이름표가 없는 값(뒤로 180° 등)이면 null */
        fun of(robot: RobotCommand): CarCommand? = entries.firstOrNull { it.robot == robot }
    }
}
