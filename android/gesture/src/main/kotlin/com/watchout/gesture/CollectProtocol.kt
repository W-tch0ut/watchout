// 데이터 모으기(#236) 규약: PC(tools/collect)가 adb 방송으로 워치 도구 앱에 보내는 명령 이름과 답(JSON),
// 기록 종류(CollectKind), 파일 이름 collect__<kind>__<yyyyMMdd-HHmmss>.csv.
// 워치 쪽(src/tools의 CollectReceiver·CollectSession)이 쓰고, PC 쪽은 이 이름 그대로 코드를 짠다. 바꾸면 PC 쪽도 같이 바꾼다.
package com.watchout.gesture

/** 데이터 모으기 기록 종류. [id]는 PC가 보내는 `kind` 값이자 파일 이름에 들어가는 글자 */
enum class CollectKind(val id: String, val label: String) {
    DAILY("daily", "일상"),
    GESTURE("gesture", "제스처"),
    FALL("fall", "낙상 시연"),
    ;

    companion object {
        /** 모르는 값이면 null (대소문자·앞뒤 공백은 봐준다) */
        fun fromId(id: String?): CollectKind? {
            val key = id?.trim()?.lowercase() ?: return null
            return entries.firstOrNull { it.id == key }
        }
    }
}

/** 지금 기록 상태 한 장. [recording]이 false면 [kind]·[file]·[startedMs]는 null, [marks]는 0 */
data class CollectStatus(
    val recording: Boolean,
    val kind: CollectKind? = null,
    val file: String? = null,
    val startedMs: Long? = null,
    val marks: Int = 0,
    /** 쉬는 동안: 마지막으로 끝난 기록 파일 이름 (없으면 null) */
    val lastFile: String? = null,
)

/**
 * PC ↔ 워치 도구 앱 데이터 모으기 규약 (#236).
 *
 * PC가 보내는 예:
 * ```
 * adb shell am broadcast -n com.watchout.mobile.tools/com.watchout.wear.collect.CollectReceiver \
 *     -a com.watchout.collect.START --es kind daily
 * ```
 * 워치는 답을 결과 글(`am broadcast`가 `data="..."`로 찍음)에 JSON 한 줄로 넣는다.
 * 결과 번호는 [RESULT_OK] 또는 [RESULT_ERROR].
 */
object CollectProtocol {
    // ── 명령 이름 ──

    const val ACTION_START = "com.watchout.collect.START"
    const val ACTION_MARK = "com.watchout.collect.MARK"
    const val ACTION_STOP = "com.watchout.collect.STOP"
    const val ACTION_STATUS = "com.watchout.collect.STATUS"

    const val EXTRA_KIND = "kind"
    const val EXTRA_HAND = "hand"
    const val EXTRA_TEXT = "text"

    const val RESULT_OK = 0
    const val RESULT_ERROR = 1

    // ── 도구 앱 → 실제 워치 앱: 기록하는 동안 감지 쉬기 (#236) ──
    // 일상 기록 중 손짓이 "이리 와"로 잡히거나, 낙상 시연이 진짜 응급 흐름(로봇카·보호자 문자)을 부르지 않게 한다.
    // 도구 앱이 실제 앱의 [PAUSE_RECEIVER]로 직접(명시적) 방송을 보낸다. 받는 쪽은 [PERMISSION_COLLECT_PAUSE]
    // (signature: 같은 키로 서명한 앱만 가짐)를 가진 앱의 방송만 받는다.

    /** 감지 쉬기. [EXTRA_UNTIL_MS]까지 (벽시계 epoch ms, 받는 쪽이 최대 3시간으로 자름, [CollectPause]) */
    const val ACTION_PAUSE_DETECTION = "com.watchout.collect.PAUSE_DETECTION"

    /** 감지 다시 켜기 */
    const val ACTION_RESUME_DETECTION = "com.watchout.collect.RESUME_DETECTION"

    const val EXTRA_UNTIL_MS = "until_ms"

    /** 쉬기·다시 켜기 방송을 보낼 수 있는 권한 (두 워치 앱이 같이 선언, protectionLevel=signature) */
    const val PERMISSION_COLLECT_PAUSE = "com.watchout.mobile.permission.COLLECT_PAUSE"

    /** 받는 앱(실제 워치 앱)과 받는 곳 */
    const val PAUSE_PACKAGE = "com.watchout.mobile"
    const val PAUSE_RECEIVER = "com.watchout.wear.core.CollectPauseReceiver"

    /** 워치 [지금 넘어집니다] 버튼이 남기는 표시 글 */
    const val MARK_FALL_DEMO = "fall_demo"

    // ── 파일 ──

    /** 파일 이름에 들어가는 시각 모양 (워치 시간대 기준) */
    const val STAMP_PATTERN = "yyyyMMdd-HHmmss"

    /** `collect__daily__20261210-141530.csv` */
    fun fileName(kind: CollectKind, stamp: String): String = "collect__${kind.id}__$stamp.csv"

    // ── 값 읽기 ──

    /** `hand` 값. `LEFT`·`RIGHT`(대소문자 무관)만 받고, 그 밖은 null */
    fun parseHand(value: String): WearingHand? = when (value.trim().uppercase()) {
        "LEFT" -> WearingHand.LEFT
        "RIGHT" -> WearingHand.RIGHT
        else -> null
    }

    // ── 답 만들기 ──

    /**
     * 상태 답. 기록 중이면
     * `{"recording":true,"kind":"daily","file":"collect__daily__...csv","started_ms":1796...,"marks":3}`,
     * 쉬는 중이면 `{"recording":false}` (+ 끝난 기록이 있으면 `"last_file"`).
     */
    fun statusJson(s: CollectStatus): String {
        val values = linkedMapOf<String, Any?>("recording" to s.recording)
        if (s.recording) {
            values["kind"] = s.kind?.id
            values["file"] = s.file
            values["started_ms"] = s.startedMs
            values["marks"] = s.marks
        } else if (s.lastFile != null) {
            values["last_file"] = s.lastFile
        }
        return Json.obj(values)
    }

    /** 오류 답 `{"error":"..."}` (결과 번호는 [RESULT_ERROR]) */
    fun errorJson(message: String): String = Json.obj(mapOf("error" to message))
}
