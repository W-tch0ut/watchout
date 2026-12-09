// 서버 함수 부르기 (#113, #118): 공통 호출([CloudCaller], 실제 [FirebaseCloudCaller]), 펫 AI petChat([CloudPetBrain]),
// 음성 받아쓰기 transcribe([CloudTranscriber]). 녹음은 저장하지 않는다. 호출 길은 주입한다 (#216, 시험은 가짜).

package com.watchout.mobile.chat

import android.util.Base64
import com.google.firebase.functions.FirebaseFunctions
import com.google.firebase.functions.FirebaseFunctionsException
import com.watchout.command.ChatEngine
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.OfflineException
import com.watchout.command.PetAnswer
import com.watchout.command.PetBrain
import com.watchout.command.RobotCommand
import com.watchout.command.fromWire
import kotlinx.coroutines.tasks.await

/** 서버 함수(firebase/functions/index.js)를 부르는 길 (#216). 실제는 [FirebaseCloudCaller], 시험은 가짜 */
fun interface CloudCaller {
    /** 함수 [name]을 부르고 돌려받은 객체(Map). 객체가 아니면 null. 실패하면 예외 */
    suspend fun call(name: String, request: Map<String, Any?>): Map<*, *>?
}

/** 녹음(m4a) → 글자. 알아듣지 못했으면 null 또는 빈 글자, 실패하면 예외 */
fun interface Transcriber {
    suspend fun transcribe(audio: ByteArray): String?
}

/**
 * Firebase 서버 함수 부르기 (#113). 로그인해 있어야 한다.
 * 서버 쪽 REGION과 같아야 한다. 새 서버 함수를 부를 때도 이것을 쓴다.
 */
class FirebaseCloudCaller : CloudCaller {
    private val functions by lazy { FirebaseFunctions.getInstance(REGION) }

    override suspend fun call(name: String, request: Map<String, Any?>): Map<*, *>? =
        functions.getHttpsCallable(name).call(request).await().getData() as? Map<*, *>

    companion object {
        const val REGION = "asia-northeast3"

        /**
         * 서버가 "오늘 쓸 수 있는 횟수를 다 썼어요"(resource-exhausted)로 거절했으면 서버가 보낸 한국어 안내,
         * 아니면 null (#217). 서버 함수는 사용자마다 하루 횟수를 센다 (firebase/functions/usage.js).
         */
        fun limitMessage(e: Throwable): String? =
            (e as? FirebaseFunctionsException)
                ?.takeIf { it.code == FirebaseFunctionsException.Code.RESOURCE_EXHAUSTED }
                ?.message
                ?.takeIf { it.isNotBlank() }
    }
}

/**
 * 서버 함수 petChat(→ OpenAI)에 묻는다.
 * 받은 명령은 [RobotCommand.fromWire]로 다시 검사한다 (서버 AI를 그대로 믿지 않는다).
 */
class CloudPetBrain(private val caller: CloudCaller, private val isOnline: () -> Boolean) : PetBrain {
    override suspend fun ask(text: String, history: List<ChatMessage>): PetAnswer {
        if (!isOnline()) throw OfflineException()
        val request = mapOf(
            "text" to text,
            "history" to history.map { mapOf("role" to if (it.role == ChatRole.USER) "user" else "pet", "text" to it.text) },
        )
        val data = try {
            caller.call("petChat", request)
        } catch (e: FirebaseFunctionsException) {
            // 하루 횟수를 다 썼으면 서버 안내를 펫 답으로 보여 준다 (#217). 다른 실패는 ChatEngine이 안내한다
            FirebaseCloudCaller.limitMessage(e)?.let { return PetAnswer(it, null) }
            throw e
        } ?: error("empty answer")
        val reply = (data["reply"] as? String)?.takeIf { it.isNotBlank() } ?: ChatEngine.NOT_UNDERSTOOD
        val command = (data["command"] as? Map<*, *>)
            ?.entries?.associate { (k, v) -> k.toString() to v }
            ?.let { RobotCommand.fromWire(it) }
        return PetAnswer(reply, command)
    }
}

/** 서버 함수 transcribe(→ OpenAI gpt-transcribe)로 녹음(m4a)을 글자로. 녹음은 어디에도 저장하지 않는다 */
class CloudTranscriber(private val caller: CloudCaller) : Transcriber {
    override suspend fun transcribe(audio: ByteArray): String? {
        val data = caller.call("transcribe", mapOf("audio" to Base64.encodeToString(audio, Base64.NO_WRAP)))
        return (data?.get("text") as? String)?.trim()
    }
}
