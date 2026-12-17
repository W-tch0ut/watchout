// 음성 명령 화면(#69)의 상태와 동작: 삼성 음성 입력(#325) 또는 누르는 동안 듣기 → VoiceConversation으로 해석 → 명령 전송 + 진동.
// 받아쓴 글자는 화면에만 보여 주고 로그로 남기지 않는다.
package com.watchout.wear.voice

import android.app.Application
import android.speech.SpeechRecognizer
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import com.watchout.command.CommandSender
import com.watchout.command.RobotCommand
import com.watchout.command.VoiceConversation
import com.watchout.command.VoiceResult
import com.watchout.gesture.WatchLink
import com.watchout.wear.core.Haptics
import com.watchout.wear.core.PhoneLink
import com.watchout.wear.core.WatchOutService
import com.watchout.wear.core.WatchState

/** 음성 화면이 그릴 상태 */
sealed interface VoiceUiState {
    /** 버튼을 기다리는 중. [hint]는 직전 결과에 대한 안내(없으면 기본 안내) */
    data class Idle(val hint: String? = null) : VoiceUiState

    /** 버튼을 누르고 있어 듣는 중. [heard]는 지금까지 받아쓴 말(화면에만 보여 준다) */
    data class Listening(val heard: String = "") : VoiceUiState

    /** 삼성 음성 입력 창이 열려 있다 (#325). 결과가 오면 [VoiceViewModel.onSamsungResult] */
    data object SamsungOpen : VoiceUiState

    /** 삼성 음성 입력도 기기 안 음성 인식도 없는 워치. 이 안내만 보여 준다. */
    data object Unavailable : VoiceUiState
}

/**
 * 워치 음성 명령 화면의 두뇌 (#69).
 *
 * 흐름: 버튼 누름 → 받아쓰기 → 받아쓴 말을 [VoiceConversation]이 해석
 *       → 알아들으면 [CommandSender]로 명령 전송 + 진동, 못 알아들으면 안내 + 다른 진동.
 *
 * 받아쓰기는 두 길 (#325, 2026-12-17 사용자 결정):
 * 1. **삼성 키보드 음성 입력**이 있으면 이것만 쓴다(펫 채팅 #113과 같음). 버튼을 누르면 삼성 입력 창이 열리고
 *    말이 끝나면 후보들이 [onSamsungResult]로 온다. 멈춤이면 바로 `stop`, "물어와"는 🐶 물어와 버튼과 같은 명령, 그 밖의 말은 **펫 채팅으로 보내**
 *    AI가 명령을 고른다(물어와·가져와 등, 채팅 창에 쳐서 보낸 것과 같음). 이 워치(SM-R935N)에서는 삼성 서버 인식이다.
 * 2. 없으면 [OnDeviceSpeechInput](기기 안 인식, 누르는 동안만 듣기, 말하는 도중 "멈춰"를 먼저 보냄).
 * 둘 다 없으면 [VoiceUiState.Unavailable].
 *
 * 받아쓴 글자는 화면 상태([VoiceUiState.Listening.heard])로만 쓰고 로그로 남기지 않는다.
 * 명령 JSON만 [lastCommandJson]과 [CommandSender]로 나간다.
 */
class VoiceViewModel(app: Application) : AndroidViewModel(app) {

    private val speech = OnDeviceSpeechInput(app)

    /** 삼성 음성 입력을 쓰는가 (#325). 있으면 기기 안 인식보다 먼저 쓴다 */
    val useSamsung: Boolean = SamsungVoiceInput.isAvailable(app)
    private val conversation = VoiceConversation()

    /** 폰으로 보낸다 → 폰이 로봇카에 전달한다 (#42). Logcat(WatchOutCmd)에도 명령 JSON을 남긴다. */
    private val sender: CommandSender = PhoneCommandSender(app)

    var state by mutableStateOf<VoiceUiState>(
        if (useSamsung || speech.isAvailable) VoiceUiState.Idle() else VoiceUiState.Unavailable,
    )
        private set

    /** 마지막으로 보낸 명령 JSON (화면 확인용) */
    var lastCommandJson by mutableStateOf<String?>(null)
        private set

    private val listener = object : OnDeviceSpeechInput.Listener {
        override fun onPartial(candidates: List<String>) {
            if (state !is VoiceUiState.Listening) return
            state = VoiceUiState.Listening(candidates.firstOrNull().orEmpty())
            // 멈춤은 문장이 끝나기를 기다리지 않는다. 후보 중 하나라도 멈춤이면 바로 보낸다.
            candidates.firstNotNullOfOrNull(conversation::onPartial)?.let(::send)
        }

        override fun onFinal(candidates: List<String>) {
            when (val result = conversation.onFinal(candidates)) {
                null -> state = VoiceUiState.Idle() // 멈춤을 이미 보냈다
                is VoiceResult.Understood -> {
                    send(result.command)
                    state = VoiceUiState.Idle()
                }
                VoiceResult.AskTarget -> {
                    vibrate(ASK_VIBRATION_MS)
                    state = VoiceUiState.Idle("어떤 물건을 가져올까요?\n다시 눌러 물건 이름을 말해 주세요")
                }
                VoiceResult.NotUnderstood -> notUnderstood()
            }
        }

        override fun onError(code: Int) {
            conversation.reset()
            state = when (code) {
                // 아무 말도 못 들었거나 알아듣지 못함
                SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> {
                    vibrateFail()
                    VoiceUiState.Idle("잘 못 들었어요. 다시 말해 주세요")
                }
                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
                    VoiceUiState.Idle("마이크 권한이 필요해요")
                // 한국어 기기 안 인식 모델이 없다 → 클라우드로 넘기지 않고 알린다
                SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED, SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE ->
                    VoiceUiState.Idle("이 워치에 한국어 음성 인식이 없어요")
                // 버튼을 너무 짧게 누르는 등 인식기가 바쁘거나 끊긴 경우
                else -> VoiceUiState.Idle("다시 한 번 눌러 주세요 (오류 $code)")
            }
        }
    }

    /**
     * 삼성 음성 입력 창을 열기 직전 (#325). 창을 열어도 되면 true.
     * 창은 화면(VoiceScreen)이 열고, 결과는 [onSamsungResult]로 받는다.
     */
    fun openSamsung(): Boolean {
        if (!useSamsung || state is VoiceUiState.SamsungOpen) return false
        conversation.startTurn()
        state = VoiceUiState.SamsungOpen
        return true
    }

    /**
     * 삼성 음성 입력 창이 닫혔다 (#325). [candidates]는 받아쓴 후보들(가장 그럴듯한 것부터), 취소했으면 빈 목록.
     * 멈춤은 바로 보내고, 그 밖의 말은 펫 채팅(폰 → `petChat`)으로 보낸다. 답은 💬 채팅 화면에 쌓인다.
     */
    fun onSamsungResult(candidates: List<String>) {
        if (state !is VoiceUiState.SamsungOpen) return
        conversation.reset()
        state = when (val route = SamsungVoiceInput.route(candidates)) {
            SamsungVoiceInput.Route.Nothing -> VoiceUiState.Idle("말을 받지 못했어요. 다시 눌러 주세요")
            SamsungVoiceInput.Route.Stop -> {
                send(RobotCommand.Stop)
                VoiceUiState.Idle("✋ 멈춤을 보냈어요")
            }
            SamsungVoiceInput.Route.Fetch -> {
                // 🐶 물어와 버튼과 같은 길 (인형 물어오기)
                WatchOutService.fetchGame(getApplication())
                vibrate(OK_VIBRATION_MS)
                VoiceUiState.Idle("🐶 물어와를 보냈어요")
            }
            is SamsungVoiceInput.Route.Chat -> {
                WatchState.chatPending = route.text
                PhoneLink.sendToPhone(getApplication(), WatchLink.MSG_CHAT, route.text)
                vibrate(OK_VIBRATION_MS)
                VoiceUiState.Idle("💬 채팅으로 보냈어요\n\"${route.text}\"")
            }
        }
    }

    /** 버튼을 누른 순간 (기기 안 인식) */
    fun startListening() {
        if (state is VoiceUiState.Unavailable || state is VoiceUiState.Listening || state is VoiceUiState.SamsungOpen) return
        conversation.startTurn()
        state = VoiceUiState.Listening()
        speech.start(listener)
    }

    /** 버튼에서 손을 뗀 순간. 지금까지 들은 말로 결과를 낸다. */
    fun finishListening() {
        if (state is VoiceUiState.Listening) speech.finish()
    }

    /** 화면을 나갈 때. 듣던 것은 버리고 마이크를 돌려준다. */
    fun leave() {
        speech.cancel()
        speech.release()
        conversation.reset()
        if (state !is VoiceUiState.Unavailable) state = VoiceUiState.Idle()
    }

    private fun send(command: RobotCommand) {
        sender.send(command)
        lastCommandJson = command.toJson()
        // 멈춤은 길고 또렷하게, 다른 명령은 짧게
        vibrate(if (command == RobotCommand.Stop) STOP_VIBRATION_MS else OK_VIBRATION_MS)
    }

    private fun notUnderstood() {
        vibrateFail()
        state = VoiceUiState.Idle("못 알아들었어요. 명령을 보내지 않았어요")
    }

    private fun vibrate(ms: Long) {
        Haptics.oneShot(getApplication(), ms)
    }

    /** "못 알아들었어요" 진동: 짧게 두 번. 명령을 보냈을 때(한 번)와 손목으로 구분된다. */
    private fun vibrateFail() {
        Haptics.pulse(getApplication(), FAIL_PATTERN_MS)
    }

    override fun onCleared() {
        speech.release()
    }

    companion object {
        private const val OK_VIBRATION_MS = 80L
        private const val STOP_VIBRATION_MS = 250L
        private const val ASK_VIBRATION_MS = 40L
        // 쉬기 0ms → 떨림 60ms → 쉬기 80ms → 떨림 60ms
        private val FAIL_PATTERN_MS = longArrayOf(0, 60, 80, 60)
    }
}
