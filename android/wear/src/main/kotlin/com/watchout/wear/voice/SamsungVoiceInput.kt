// 삼성 키보드 음성 입력(#113 펫 채팅, #325 음성 명령): RECOGNIZE_SPEECH를 삼성 키보드에 보내 받아쓴 글자를 받는다.
// 이 워치(SM-R935N)에서는 삼성 서버 인식이다(logcat SecCloudRecognizer). 받아쓴 글자는 로그에 남기지 않는다.
package com.watchout.wear.voice

import android.app.RemoteInput
import android.content.Context
import android.content.Intent
import android.speech.RecognizerIntent
import com.watchout.command.VoiceCommandParser

/**
 * 삼성 키보드(음성 입력기)로 한 번 말하고 받아쓴 글자를 받는 길.
 *
 * 펫 채팅(#113)과 음성 명령(#325)이 같이 쓴다. 삼성 입력 창이 말이 끝날 때까지 듣고 결과를 한 번에 돌려준다
 * (말하는 도중의 받아쓰기는 받지 못한다).
 */
object SamsungVoiceInput {

    /** 삼성 키보드(음성 입력기) 패키지 */
    const val PACKAGE = "com.samsung.android.honeyboard"

    /** 삼성 음성 입력을 여는 요청. [prompt]는 입력 창에 보이는 안내 */
    fun intent(prompt: String): Intent =
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .setPackage(PACKAGE)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR")
            .putExtra(RecognizerIntent.EXTRA_PROMPT, prompt)

    /** 이 워치에 삼성 음성 입력이 있는가 (매니페스트 queries에 RECOGNIZE_SPEECH가 있어야 보인다) */
    fun isAvailable(context: Context): Boolean = intent("").resolveActivity(context.packageManager) != null

    /**
     * 입력 창이 돌려준 결과에서 받아쓴 후보들 (가장 그럴듯한 것부터).
     * 음성 결과(EXTRA_RESULTS) 또는 키보드로 친 글자(RemoteInput) 둘 다 받는다. 없으면 빈 목록
     */
    fun candidates(data: Intent?): List<String> {
        if (data == null) return emptyList()
        val spoken = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS).orEmpty()
        val typed = RemoteInput.getResultsFromIntent(data)
            ?.let { b -> b.keySet().mapNotNull { b.getCharSequence(it)?.toString() } }
            .orEmpty()
        return cleanCandidates(spoken + typed)
    }

    /** 음성 명령 화면에서 받아쓴 말을 어디로 보낼지 (#325) */
    sealed interface Route {
        /** 아무 말도 못 받음 */
        data object Nothing : Route

        /** 멈춤 낱말이 들어 있다 → 서버를 기다리지 않고 바로 멈춤 */
        data object Stop : Route

        /** "물어와" → 🐶 물어와 버튼과 같은 명령(인형 물어오기, `grab` + `game:"fetch"`)을 바로 보낸다 */
        data object Fetch : Route

        /** 그 밖의 말 → 펫 채팅으로 보내 AI가 명령을 고른다(물어와·가져와 등, 펫 채팅 #113과 같은 길) */
        data class Chat(val text: String) : Route
    }

    /** "물어와"로 보는 말 (띄어쓰기·부호 지운 뒤). "물어봐"(묻기)는 넣지 않는다 */
    private val FETCH_WORDS = listOf("물어와", "물어오", "물어다")

    /** 채팅으로 보내는 말의 최대 글자 수 (펫 채팅 화면과 같음) */
    const val MAX_CHAT_CHARS = 200

    /**
     * 받아쓴 후보들로 갈 길을 고른다 (#325, 2026-12-17 사용자 결정: 삼성 입력 창의 말을 채팅으로 보낸다).
     * 후보 중 하나라도 멈춤이면 [Route.Stop] (멈춤은 늘 먼저, CLAUDE.md). 가장 그럴듯한 후보가 "물어와"면 [Route.Fetch]
     * (🐶 물어와 버튼과 같음, 채팅 AI는 "무엇을?"으로 되물어서 거치지 않음). 아니면 가장 그럴듯한 후보를 채팅으로.
     */
    fun route(candidates: List<String>): Route {
        val clean = cleanCandidates(candidates)
        return when {
            clean.isEmpty() -> Route.Nothing
            clean.any(VoiceCommandParser::isStop) -> Route.Stop
            VoiceCommandParser.normalize(clean.first()).let { t -> FETCH_WORDS.any { it in t } } -> Route.Fetch
            else -> Route.Chat(clean.first().take(MAX_CHAT_CHARS))
        }
    }

    /** 앞뒤 공백을 지우고 빈 것·같은 것을 뺀다 */
    fun cleanCandidates(raw: List<String>): List<String> = raw.map { it.trim() }.filter { it.isNotEmpty() }.distinct()
}
