// 서버 함수 부르기 (#113, #118): 공통 호출([CloudFunctions]), 펫 AI petChat([CloudPetBrain]),
// 음성 받아쓰기 transcribe([CloudTranscriber]). 녹음은 저장하지 않는다.

package com.watchout.mobile.chat

import android.content.Context
import android.util.Base64
import com.google.firebase.functions.FirebaseFunctions
import com.watchout.command.ChatEngine
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.OfflineException
import com.watchout.command.PetAnswer
import com.watchout.command.PetBrain
import com.watchout.command.RobotCommand
import com.watchout.command.fromWire
import kotlinx.coroutines.tasks.await

/**
 * 서버 함수(firebase/functions/index.js) 부르기 (#113). 로그인해 있어야 한다.
 * 서버 쪽 REGION과 같아야 한다. 새 서버 함수를 부를 때도 [call]을 쓴다.
 */
object CloudFunctions {
    const val REGION = "asia-northeast3"

    private val functions by lazy { FirebaseFunctions.getInstance(REGION) }

    /** 함수 [name]을 부르고 돌려받은 객체(Map). 객체가 아니면 null */
    suspend fun call(name: String, request: Map<String, Any?>): Map<*, *>? =
        functions.getHttpsCallable(name).call(request).await().getData() as? Map<*, *>
}

/**
 * 서버 함수 petChat(→ OpenAI)에 묻는다.
 * 받은 명령은 [RobotCommand.fromWire]로 다시 검사한다 (서버 AI를 그대로 믿지 않는다).
 */
class CloudPetBrain(private val app: Context) : PetBrain {
    override suspend fun ask(text: String, history: List<ChatMessage>): PetAnswer {
        if (!Net.isOnline(app)) throw OfflineException()
        val request = mapOf(
            "text" to text,
            "history" to history.map { mapOf("role" to if (it.role == ChatRole.USER) "user" else "pet", "text" to it.text) },
        )
        val data = CloudFunctions.call("petChat", request) ?: error("empty answer")
        val reply = (data["reply"] as? String)?.takeIf { it.isNotBlank() } ?: ChatEngine.NOT_UNDERSTOOD
        val command = (data["command"] as? Map<*, *>)
            ?.entries?.associate { (k, v) -> k.toString() to v }
            ?.let { RobotCommand.fromWire(it) }
        return PetAnswer(reply, command)
    }
}

/** 서버 함수 transcribe(→ OpenAI gpt-transcribe)로 녹음(m4a)을 글자로. 녹음은 어디에도 저장하지 않는다 */
class CloudTranscriber {
    suspend fun transcribe(audio: ByteArray): String? {
        val data = CloudFunctions.call("transcribe", mapOf("audio" to Base64.encodeToString(audio, Base64.NO_WRAP)))
        return (data?.get("text") as? String)?.trim()
    }
}
