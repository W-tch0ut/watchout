// 채팅 한 줄의 저장·전송 모양(키 r·t·ts·c·w) (#113). 폰 파일·서버·워치가 같은 키를 쓴다.
// 키와 값 바꾸기는 공용 WatchLink(:gesture)에 있고 워치도 같은 것을 쓴다 (#215). 여기는 org.json·Firestore 쪽 포장만.

package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import com.watchout.gesture.WatchLink
import org.json.JSONObject

/**
 * 채팅 한 줄을 저장·전송하는 모양 (#113). 폰 파일([ChatStore]), 서버([ChatCloud]), 워치(`/watchout/chat`)가 모두 이 키를 쓴다.
 * 키: r("u" 사용자 / "p" 펫), t(글), ts(보낸 시각 ms), c(로봇카 명령 이름, 없으면 null), w(워치에서 보냄).
 * 키는 [WatchLink.chatFields] 한 곳에서 정하고 워치도 그것으로 읽는다 (#215). **키를 바꾸면 보안 규칙도 같이 바꾼다.**
 */
object ChatCodec {
    /** 키 → 값 (Firestore 문서·JSON 객체 공통) */
    fun toFields(m: ChatMessage, maxText: Int = Int.MAX_VALUE): Map<String, Any?> = WatchLink.chatFields(m, maxText)

    /**
     * 키로 값을 읽는 함수 → 한 줄. 없는 값은 기본값으로.
     * @param fallbackTs 시각이 없거나 0일 때 쓸 값
     */
    fun fromFields(get: (String) -> Any?, fallbackTs: Long = 0L): ChatMessage = WatchLink.chatMessage(get, fallbackTs)

    fun toJson(m: ChatMessage): JSONObject =
        JSONObject().apply { toFields(m).forEach { (k, v) -> put(k, v ?: JSONObject.NULL) } }

    fun fromJson(o: JSONObject, fallbackTs: Long = 0L): ChatMessage =
        fromFields({ k -> if (o.isNull(k)) null else o.opt(k) }, fallbackTs)
}
