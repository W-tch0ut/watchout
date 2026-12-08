// 채팅 한 줄의 저장·전송 모양(키 r·t·ts·c·w) (#113). 폰 파일·서버·워치가 같은 키를 쓴다.

package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import org.json.JSONObject

/**
 * 채팅 한 줄을 저장·전송하는 모양 (#113). 폰 파일([ChatStore]), 서버([ChatCloud]), 워치(`/watchout/chat`)가 모두 이 키를 쓴다.
 * 키: r("u" 사용자 / "p" 펫), t(글), ts(보낸 시각 ms), c(로봇카 명령 이름, 없으면 null), w(워치에서 보냄).
 * 워치 쪽 읽기는 android/wear/.../demo/PhoneLink.kt. **키를 바꾸면 워치도 같이 바꾼다.**
 */
object ChatCodec {
    /** 키 → 값 (Firestore 문서·JSON 객체 공통) */
    fun toFields(m: ChatMessage, maxText: Int = Int.MAX_VALUE): Map<String, Any?> = linkedMapOf(
        "r" to if (m.role == ChatRole.USER) "u" else "p",
        "t" to m.text.take(maxText),
        "ts" to m.timeMs,
        "c" to m.commandLabel,
        "w" to m.fromWatch,
    )

    /**
     * 키로 값을 읽는 함수 → 한 줄. 없는 값은 기본값으로.
     * @param fallbackTs 시각이 없거나 0일 때 쓸 값
     */
    fun fromFields(get: (String) -> Any?, fallbackTs: Long = 0L): ChatMessage = ChatMessage(
        role = if (get("r") == "u") ChatRole.USER else ChatRole.PET,
        text = get("t") as? String ?: "",
        timeMs = (get("ts") as? Number)?.toLong()?.takeIf { it > 0 } ?: fallbackTs,
        commandLabel = get("c") as? String,
        fromWatch = get("w") as? Boolean ?: false,
    )

    fun toJson(m: ChatMessage): JSONObject =
        JSONObject().apply { toFields(m).forEach { (k, v) -> put(k, v ?: JSONObject.NULL) } }

    fun fromJson(o: JSONObject, fallbackTs: Long = 0L): ChatMessage =
        fromFields({ k -> if (o.isNull(k)) null else o.opt(k) }, fallbackTs)
}
