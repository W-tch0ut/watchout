// 💬 펫 채팅 대화방의 두뇌 (#113, #216): 말 처리(낱말 해석 → 서버 AI → 로봇카 명령), 음성 받아쓰기,
// 보호자 모드 질문 전달, 계정별 저장(폰·서버)과 워치 동기화. 안드로이드·Firebase는 주입받아 PC에서 시험한다.

package com.watchout.mobile.chat

import com.watchout.command.ChatEngine
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.PetBrain
import com.watchout.command.RobotCommand
import com.watchout.command.VoiceCommandParser
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** 보호자 모드: 말은 서버를 거쳐 환자 폰에 묻는다 ([GuardianRelay]) */
data class RemoteTarget(val patientUid: String, val guardianUid: String, val guardianName: String)

/**
 * 💬 펫 채팅의 대화방 (#113). 폰 화면과 워치(폰을 거쳐)가 같은 대화를 본다. 앱에 하나 ([ChatHub]가 감싼다).
 *
 * - 폰 채팅 탭에서 말하거나 워치가 보내면 [say]가 처리한다: [ChatEngine] 낱말 해석기 → 못 알아들으면 서버 AI → 로봇카로 명령.
 * - 보호자 모드([remote])면 말은 서버를 거쳐 환자 폰에 묻는다.
 * - 대화는 계정마다 폰 안 파일([ChatStore])과 서버([ChatCloudStore])에 저장한다. 최근 대화는 워치에도 보낸다.
 *
 * **잠그는 방법은 하나 (#216).** 상태(지금 대화 [current]·화면 줄)는 [scope]의 스레드(앱에서는 메인) 하나에서만 바꾸고,
 * 밖에서 부르는 함수는 모두 그 [scope]로 넘긴다(그래서 부른 순서대로 처리된다). [lock](Mutex)은 "한 번에 한 말씩"만 맡는다.
 * 서버 AI가 답하는 동안 계정이 바뀌거나 대화를 지우면, 늦게 온 답은 **말을 시작한 계정**에 저장하고(바뀐 경우)
 * 지운 대화에는 다시 넣지 않는다. 파일 읽기·쓰기는 [io]에서 한다 (메인 스레드를 막지 않게).
 *
 * @param localStore 계정의 폰 안 저장 파일 (예전 파일 옮기기 포함. 파일을 열지는 않는다)
 * @param watchCopy 워치에 보내 뒀던 최근 대화 (로그인하지 않았을 때 되살리기). 없으면 빈 목록
 * @param publishToWatch 최근 대화 [TO_WATCH]줄을 워치에 보낸다
 * @param sendVoiceText 워치가 받아쓰기만 부탁했을 때 글자를 돌려준다
 * @param askPatient 보호자 모드: 환자 폰에 묻고 답 (없으면 null)
 * @param log 🚗 탭 "최근 일"에 남기기
 * @param warn 개발용 로그 (개인정보·대화 내용은 넣지 않는다)
 */
class ChatRoom(
    private val cloud: ChatCloudStore,
    private val localStore: (uid: String?) -> ChatStore,
    private val watchCopy: suspend () -> List<ChatMessage>,
    brain: PetBrain?,
    private val transcriber: Transcriber,
    private val sendToCar: (RobotCommand) -> Boolean,
    private val publishToWatch: (List<ChatMessage>) -> Unit,
    private val sendVoiceText: suspend (String) -> Unit,
    private val askPatient: suspend (RemoteTarget, String) -> String?,
    private val isOnline: () -> Boolean,
    private val log: (String) -> Unit,
    private val scope: CoroutineScope,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val clock: () -> Long = System::currentTimeMillis,
    private val warn: (String) -> Unit = {},
) {
    // ── 상태 ([scope] 스레드에서만 바꾼다) ──────────────

    private val lock = Mutex()

    /**
     * 지금 열린 대화. 계정을 바꾸거나 대화를 지우면 새 객체로 바뀐다.
     * 처리 중인 말은 시작할 때의 객체를 쥐고 있다가, 끝날 때 아직 같은 대화인지 본다.
     */
    private class Conversation(val uid: String?, val store: ChatStore) {
        var cleared = false
    }

    private var current: Conversation? = null

    /** 서버에서 지우다 실패한 계정. 다음에 그 계정을 열 때 다시 지우고, 그 전에는 서버에서 되살리지 않는다 */
    private val cloudClearPending = mutableSetOf<String>()

    private val engine = ChatEngine(brain = brain, send = sendToCar, now = clock)

    private fun greeting() =
        ChatMessage(ChatRole.PET, "안녕하세요, 멍멍이예요. '이리 와', '휴대폰 가져다줘'처럼 편하게 말해 주세요.", clock())

    private val _messages = MutableStateFlow(listOf(greeting()))
    val messages: StateFlow<List<ChatMessage>> = _messages.asStateFlow()

    private val _thinking = MutableStateFlow(false)

    /** 지금 펫이 생각 중인가 (서버에 묻는 중) */
    val thinking: StateFlow<Boolean> = _thinking.asStateFlow()

    private val _listening = MutableStateFlow(false)

    /** 지금 녹음을 글자로 바꾸는 중인가 */
    val listening: StateFlow<Boolean> = _listening.asStateFlow()

    /** 보호자 모드면 묻는 곳. 환자 모드·로그아웃이면 null ([com.watchout.mobile.session.AccountSession]이 정한다) */
    @Volatile
    var remote: RemoteTarget? = null

    // ── 계정 ──────────────────────────────────────────

    /**
     * 계정의 대화를 연다 (앱 시작·로그인·푸시로 깨어날 때). 계정마다 폰 안 파일과 서버에 따로 저장한다.
     * 폰에 없으면 서버에서 되살린다. 로그인하지 않았으면 워치에 보내 뒀던 최근 대화에서 되살린다
     * (워치 사본은 어느 계정 대화인지 몰라서 로그인한 계정에는 쓰지 않는다).
     */
    fun useAccount(uid: String?): Job = scope.launch {
        if (current != null && current?.uid == uid) return@launch
        // 여기까지는 멈추지 않고 바로 바꾼다: 뒤에 부른 말(say 등)이 새 계정의 대화를 잡게
        val conv = Conversation(uid, localStore(uid))
        current = conv
        _messages.value = listOf(greeting()) // 앞 계정의 대화가 보이지 않게
        val saved = lock.withLock {
            val saved = withContext(io) { runCatching { conv.store.load() }.getOrDefault(emptyList()) }
            if (current === conv && saved.isNotEmpty()) _messages.value = saved
            saved
        }
        if (uid != null && uid in cloudClearPending) {
            clearCloud(uid)
            return@launch // 지우지 못한 서버 기록은 되살리지 않는다
        }
        if (saved.isNotEmpty()) return@launch
        val lines = if (uid != null) {
            try {
                cloud.loadRecent(uid)
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                warn("서버 채팅 기록을 읽지 못했어요 (${e.javaClass.simpleName})")
                emptyList()
            }
        } else {
            runCatching { watchCopy() }.getOrDefault(emptyList())
        }
        if (lines.isNotEmpty()) lock.withLock { replaceIfFresh(conv, lines) }
    }

    /** 되살린 기록으로 채운다. 그사이 계정이 바뀌었거나 새 대화가 생겼으면 건드리지 않는다 (lock 안에서) */
    private suspend fun replaceIfFresh(conv: Conversation, lines: List<ChatMessage>) {
        if (current !== conv || _messages.value.size > 1) return
        _messages.value = lines
        save(conv, lines)
    }

    // ── 대화 ──────────────────────────────────────────

    fun say(text: String, fromWatch: Boolean = false) {
        remote?.let { target ->
            sayToPatient(target, text)
            return
        }
        // 멈춤은 가장 먼저 (CLAUDE.md): 앞의 말이 서버 AI를 기다리며 줄을 잡고 있어도 기다리지 않고 바로 보낸다.
        // 대화 기록은 아래에서 평소처럼 남는다 (멈춤을 두 번 보내도 로봇카는 그냥 멈춰 있다)
        if (VoiceCommandParser.isStop(text)) sendToCar(RobotCommand.Stop)
        scope.launch {
            val conv = current
            lock.withLock {
                _thinking.value = true
                try {
                    val lines = engine.handle(text, _messages.value, fromWatch)
                    if (lines.isEmpty()) return@withLock
                    append(conv, lines)
                    lines.firstOrNull { it.commandLabel != null }?.let {
                        log("💬 ${if (fromWatch) "워치" else "채팅"} → ${it.commandLabel}")
                    }
                } finally {
                    _thinking.value = false
                }
            }
        }
    }

    /**
     * 녹음한 말(m4a) → 서버 음성 인식 → 글자 → [say] (#113).
     * 녹음은 서버(OpenAI)로 가서 글자로만 돌아온다. 폰·서버 어디에도 저장하지 않는다.
     */
    fun hear(audio: ByteArray, fromWatch: Boolean = false) {
        scope.launch {
            val conv = current
            if (!isOnline()) {
                petSays(conv, Net.OFFLINE)
                return@launch
            }
            _listening.value = true
            val text = try {
                transcriber.transcribe(audio)
            } catch (ce: CancellationException) {
                throw ce
            } catch (_: Exception) {
                null
            } finally {
                _listening.value = false
            }
            if (text.isNullOrBlank()) petSays(conv, "잘 못 들었어요. 다시 말해 주세요.") else say(text, fromWatch)
        }
    }

    /** 워치가 받아쓰기만 부탁했다 → 글자를 워치에 돌려준다. 워치가 확인한 뒤 보낸다 (#113) */
    fun transcribeForWatch(audio: ByteArray) {
        scope.launch {
            val text = try {
                transcriber.transcribe(audio).orEmpty()
            } catch (ce: CancellationException) {
                throw ce
            } catch (_: Exception) {
                ""
            }
            sendVoiceText(text)
        }
    }

    /** 기록만 남기는 펫의 한 줄 (예: "보호자 OO님이 로봇카로 상태를 확인했어요.") */
    fun addLog(text: String) {
        scope.launch { petSays(current, text) }
    }

    /** 보호자 모드: 환자 폰에 묻고, 답(로봇카가 본 상태)을 대화에 넣는다 */
    private fun sayToPatient(target: RemoteTarget, text: String) {
        val said = text.trim().take(GUARDIAN_TEXT_MAX)
        if (said.isEmpty()) return
        scope.launch {
            val conv = current
            lock.withLock {
                _thinking.value = true
                val answer = try {
                    append(conv, listOf(ChatMessage(ChatRole.USER, said, clock())))
                    when {
                        !isOnline() -> Net.OFFLINE
                        else -> try {
                            askPatient(target, said)
                        } catch (ce: CancellationException) {
                            throw ce
                        } catch (e: Exception) {
                            warn("가족 폰에 묻지 못했어요 (${e.javaClass.simpleName})")
                            null
                        } ?: NO_PATIENT_ANSWER
                    }
                } finally {
                    _thinking.value = false
                }
                append(conv, listOf(ChatMessage(ChatRole.PET, answer, clock())))
            }
        }
    }

    private suspend fun petSays(conv: Conversation?, text: String) {
        lock.withLock { append(conv, listOf(ChatMessage(ChatRole.PET, text, clock()))) }
    }

    /**
     * 대화 [conv]에 줄을 더하고 폰·서버에 저장한 뒤 워치에 보낸다 (lock 안에서 부른다).
     * 그사이 대화를 지웠으면 버리고, 계정이 바뀌었으면 화면은 두고 원래 계정에만 저장한다.
     */
    private suspend fun append(conv: Conversation?, lines: List<ChatMessage>) {
        if (conv == null || conv.cleared) return
        if (conv === current) {
            _messages.value = (_messages.value + lines).takeLast(KEEP)
            save(conv, _messages.value)
            publishToWatch(_messages.value.takeLast(TO_WATCH))
        } else {
            save(conv, withContext(io) { runCatching { conv.store.load() }.getOrDefault(emptyList()) } + lines)
        }
        conv.uid?.let { uid ->
            lines.forEach { line ->
                // 서버가 거절해도 대화는 막지 않는다. 폰 파일에는 남아 있다. 내용은 로그에 남기지 않는다
                cloud.append(uid, line) { e -> warn("채팅 한 줄을 서버에 올리지 못했어요 (${e.javaClass.simpleName})") }
            }
        }
    }

    /** 폰 파일에 저장 (최대 1MB라 [io]에서). 실패해도 대화는 막지 않는다 */
    private suspend fun save(conv: Conversation, lines: List<ChatMessage>) {
        withContext(io) {
            try {
                conv.store.save(lines)
            } catch (e: Exception) {
                warn("채팅 기록을 폰에 저장하지 못했어요 (${e.javaClass.simpleName})")
            }
        }
    }

    // ── 지우기·내보내기 ────────────────────────────────

    /** 대화 기록을 지운다 (지우기·계정 초기화). 폰과 서버 모두. 처리 중이던 말의 답은 다시 넣지 않는다 */
    fun clear(): Job = scope.launch {
        val old = current
        if (old != null) {
            old.cleared = true
            current = Conversation(old.uid, old.store)
        }
        _messages.value = listOf(greeting())
        publishToWatch(_messages.value.takeLast(TO_WATCH))
        if (old == null) return@launch
        // 새 대화의 저장(lock 안)보다 먼저 지운다: 같은 파일을 쓴다
        lock.withLock { withContext(io) { runCatching { old.store.clear() } } }
        old.uid?.let { clearCloud(it) }
    }

    /** 서버 기록을 지운다. 실패하면 기억해 두고 다음에 그 계정을 열 때 다시 지운다 */
    private suspend fun clearCloud(uid: String) {
        try {
            cloud.clear(uid)
            cloudClearPending.remove(uid)
        } catch (ce: CancellationException) {
            throw ce
        } catch (e: Exception) {
            cloudClearPending.add(uid)
            warn("서버 채팅 기록을 지우지 못했어요, 다음에 다시 지워요 (${e.javaClass.simpleName})")
        }
    }

    /** 채팅 기록을 글자로 (내보내기, #113). 예: 2026-12-02 오전 10:30 [나·워치] 이리 와 */
    fun exportText(petName: String): String {
        val f = SimpleDateFormat("yyyy-MM-dd a h:mm", Locale.KOREA)
        return buildString {
            append("WatchOut 채팅 기록 (").append(f.format(Date(clock()))).append(" 내보냄)\n\n")
            _messages.value.forEach { m ->
                val who = if (m.role == ChatRole.USER) (if (m.fromWatch) "나·워치" else "나") else petName
                append(f.format(Date(m.timeMs))).append(" [").append(who).append("] ").append(m.text)
                m.commandLabel?.takeIf { m.role == ChatRole.PET }?.let { append("  (로봇카: ").append(it).append(")") }
                append("\n")
            }
        }
    }

    companion object {
        const val KEEP = ChatStore.KEEP

        /** 워치에 보내는 최근 줄 수 */
        const val TO_WATCH = 12

        /** 보호자가 한 번에 물을 수 있는 글자 수 */
        const val GUARDIAN_TEXT_MAX = 200

        const val NO_PATIENT_ANSWER = "가족 폰이 꺼져 있어서 대답을 받지 못했어요. 잠시 뒤 다시 물어봐 주세요."
    }
}
