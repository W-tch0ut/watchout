// 💬 펫 채팅 대화방 (#113): 말 처리(낱말 해석 → 서버 AI → 로봇카 명령), 음성 받아쓰기,
// 보호자 모드 질문 전달, 계정별 저장(폰·서버)과 워치 동기화. 화면과 워치가 같은 대화를 본다.

package com.watchout.mobile.chat

import android.content.Context
import android.net.Uri
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.watchout.command.ChatEngine
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.RobotCommand
import com.watchout.command.VoiceCommandParser
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.WatchLink
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.ForwardResult
import com.watchout.mobile.car.PhoneCarCommands
import com.watchout.mobile.car.WatchBridge
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 💬 펫 채팅의 대화방 (#113). 폰 화면과 워치(폰을 거쳐)가 같은 대화를 본다.
 *
 * - 폰 채팅 탭에서 말하거나, 워치가 [WatchLink.MSG_CHAT]으로 보내면 [say]가 처리한다.
 * - 처리는 [ChatEngine]: 낱말 해석기 → 못 알아들으면 서버 AI([CloudPetBrain]) → 로봇카로 명령.
 * - 보호자 모드([remote])면 말은 서버를 거쳐 환자 폰에 묻는다 ([GuardianRelay]).
 * - 대화는 계정마다 폰 안 파일([ChatStore])과 서버([ChatCloud])에 저장한다. 최근 대화는 워치에도 보낸다.
 *
 * 한 번에 한 말씩 처리한다([lock]). 서버 AI가 답하는 동안 계정이 바뀌거나 대화를 지우면,
 * 늦게 온 답은 **말을 시작한 계정**에 저장하고(바뀐 경우) 지운 대화에는 다시 넣지 않는다.
 */
object ChatHub {
    private const val KEEP = ChatStore.KEEP

    /** 워치에 보내는 최근 줄 수 */
    private const val TO_WATCH = 12

    /** 보호자가 한 번에 물을 수 있는 글자 수 */
    private const val GUARDIAN_TEXT_MAX = 200

    // ── 상태 ──────────────────────────────────────────

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val lock = Mutex()

    private fun greeting() =
        ChatMessage(ChatRole.PET, "안녕하세요, 멍멍이예요. '이리 와', '휴대폰 가져다줘'처럼 편하게 말해 주세요.", System.currentTimeMillis())

    /**
     * 지금 열린 대화. 계정을 바꾸거나 대화를 지우면 새 객체로 바뀐다.
     * 처리 중인 말은 시작할 때의 객체를 쥐고 있다가, 끝날 때 아직 같은 대화인지 본다.
     */
    private class Conversation(val uid: String?, val store: ChatStore) {
        @Volatile
        var cleared = false
    }

    @Volatile
    private var current: Conversation? = null

    private val _messages = MutableStateFlow(listOf(greeting()))
    val messages: StateFlow<List<ChatMessage>> = _messages.asStateFlow()

    private val _thinking = MutableStateFlow(false)

    /** 지금 펫이 생각 중인가 (서버에 묻는 중) */
    val thinking: StateFlow<Boolean> = _thinking.asStateFlow()

    private val _listening = MutableStateFlow(false)

    /** 지금 녹음을 글자로 바꾸는 중인가 */
    val listening: StateFlow<Boolean> = _listening.asStateFlow()

    /** 보호자 모드: 말은 서버를 거쳐 환자 폰에 묻는다. 환자 모드·로그아웃이면 null */
    data class RemoteTarget(val patientUid: String, val guardianUid: String, val guardianName: String)

    @Volatile
    var remote: RemoteTarget? = null

    private var engine: ChatEngine? = null
    private val transcriber by lazy { CloudTranscriber() }

    private fun engine(context: Context) = engine ?: ChatEngine(
        brain = CloudPetBrain(context.applicationContext),
        send = { cmd -> sendToCar(context, cmd) },
    ).also { engine = it }

    // ── 계정 ──────────────────────────────────────────

    /**
     * 계정의 대화를 연다 (앱 시작·로그인·푸시로 깨어날 때). 계정마다 폰 안 파일과 서버에 따로 저장한다.
     * 폰에 없으면 서버에서 되살린다. 로그인하지 않았으면 워치에 보내 뒀던 최근 대화에서 되살린다
     * (워치 사본은 어느 계정 대화인지 몰라서 로그인한 계정에는 쓰지 않는다).
     */
    @Synchronized
    fun useAccount(context: Context, uid: String?) {
        if (current != null && current?.uid == uid) return
        val app = context.applicationContext
        val file = File(app.filesDir, ChatStore.fileName(uid))
        // 예전(계정 구분 전) 기록은 처음 로그인한 계정으로 옮긴다
        val legacy = File(app.filesDir, ChatStore.FILE_NAME)
        if (uid != null && !file.exists() && legacy.exists()) legacy.renameTo(file)
        val conv = Conversation(uid, ChatStore(file))
        current = conv
        val saved = conv.store.load()
        _messages.value = saved.ifEmpty { listOf(greeting()) }
        if (saved.isEmpty()) {
            if (uid != null) restoreFromCloud(conv) else restoreFromWatchCopy(app, conv)
        }
    }

    private fun restoreFromCloud(conv: Conversation) {
        val uid = conv.uid ?: return
        scope.launch {
            val lines = ChatCloud.loadRecent(uid)
            if (lines.isEmpty()) return@launch
            lock.withLock { replaceIfFresh(conv, lines) }
        }
    }

    private fun restoreFromWatchCopy(app: Context, conv: Conversation) {
        val uri = Uri.Builder().scheme("wear").path(WatchLink.PATH_CHAT).build()
        Wearable.getDataClient(app).getDataItems(uri).addOnSuccessListener { items ->
            val text = items.lastOrNull()?.let { DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON) }
            items.release()
            val lines = text?.let(::parseWatchCopy).orEmpty()
            if (lines.isEmpty()) return@addOnSuccessListener
            scope.launch { lock.withLock { replaceIfFresh(conv, lines) } }
        }
    }

    /** 되살린 기록으로 채운다. 그사이 계정이 바뀌었거나 새 대화가 생겼으면 건드리지 않는다 (lock 안에서) */
    private suspend fun replaceIfFresh(conv: Conversation, lines: List<ChatMessage>) {
        if (current !== conv || _messages.value.size > 1) return
        _messages.value = lines
        save(conv, lines)
    }

    private fun parseWatchCopy(json: String): List<ChatMessage> = runCatching {
        val arr = JSONArray(json)
        val now = System.currentTimeMillis()
        (0 until arr.length()).map { i -> ChatCodec.fromJson(arr.getJSONObject(i), fallbackTs = now) }
    }.getOrDefault(emptyList())

    // ── 대화 ──────────────────────────────────────────

    fun say(context: Context, text: String, fromWatch: Boolean = false) {
        val app = context.applicationContext
        remote?.let { target ->
            sayToPatient(app, target, text)
            return
        }
        // 멈춤은 가장 먼저 (CLAUDE.md): 앞의 말이 서버 AI를 기다리며 줄을 잡고 있어도 기다리지 않고 바로 보낸다.
        // 대화 기록은 아래에서 평소처럼 남는다 (멈춤을 두 번 보내도 로봇카는 그냥 멈춰 있다)
        if (VoiceCommandParser.isStop(text)) sendToCar(app, RobotCommand.Stop)
        val conv = current
        scope.launch {
            lock.withLock {
                _thinking.value = true
                try {
                    val lines = engine(app).handle(text, _messages.value, fromWatch)
                    if (lines.isEmpty()) return@withLock
                    append(app, conv, lines)
                    lines.firstOrNull { it.commandLabel != null }?.let {
                        CarHub.log("💬 ${if (fromWatch) "워치" else "채팅"} → ${it.commandLabel}")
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
    fun hear(context: Context, audio: ByteArray, fromWatch: Boolean = false) {
        val app = context.applicationContext
        val conv = current
        scope.launch {
            if (!Net.isOnline(app)) {
                petSays(app, conv, Net.OFFLINE)
                return@launch
            }
            _listening.value = true
            val text = try {
                transcriber.transcribe(audio)
            } catch (_: Exception) {
                null
            } finally {
                _listening.value = false
            }
            if (text.isNullOrBlank()) petSays(app, conv, "잘 못 들었어요. 다시 말해 주세요.") else say(app, text, fromWatch)
        }
    }

    /** 워치가 받아쓰기만 부탁했다 → 글자를 워치에 돌려준다. 워치가 확인한 뒤 보낸다 (#113) */
    fun transcribeForWatch(context: Context, audio: ByteArray) {
        val app = context.applicationContext
        scope.launch {
            val text = runCatching { transcriber.transcribe(audio) }.getOrNull().orEmpty()
            WatchBridge.send(app, WatchLink.MSG_VOICE_TEXT, text)
        }
    }

    /** 기록만 남기는 펫의 한 줄 (예: "보호자 OO님이 로봇카로 상태를 확인했어요.") */
    fun addLog(context: Context, text: String) {
        val app = context.applicationContext
        val conv = current
        scope.launch { petSays(app, conv, text) }
    }

    /** 보호자 모드: 환자 폰에 묻고, 답(로봇카가 본 상태)을 대화에 넣는다 */
    private fun sayToPatient(app: Context, target: RemoteTarget, text: String) {
        val said = text.trim().take(GUARDIAN_TEXT_MAX)
        if (said.isEmpty()) return
        val conv = current
        scope.launch {
            lock.withLock {
                _thinking.value = true
                val answer = try {
                    append(app, conv, listOf(ChatMessage(ChatRole.USER, said, System.currentTimeMillis())))
                    when {
                        !Net.isOnline(app) -> Net.OFFLINE
                        else -> runCatching { GuardianRelay.ask(target.patientUid, target.guardianUid, target.guardianName, said) }
                            .getOrNull()
                            ?: "가족 폰이 꺼져 있어서 대답을 받지 못했어요. 잠시 뒤 다시 물어봐 주세요."
                    }
                } finally {
                    _thinking.value = false
                }
                append(app, conv, listOf(ChatMessage(ChatRole.PET, answer, System.currentTimeMillis())))
            }
        }
    }

    private suspend fun petSays(app: Context, conv: Conversation?, text: String) {
        lock.withLock { append(app, conv, listOf(ChatMessage(ChatRole.PET, text, System.currentTimeMillis()))) }
    }

    /**
     * 대화 [conv]에 줄을 더하고 폰·서버에 저장한 뒤 워치에 보낸다 (lock 안에서 부른다).
     * 그사이 대화를 지웠으면 버리고, 계정이 바뀌었으면 화면은 두고 원래 계정에만 저장한다.
     */
    private suspend fun append(app: Context, conv: Conversation?, lines: List<ChatMessage>) {
        if (conv == null || conv.cleared) return
        if (conv === current) {
            _messages.value = (_messages.value + lines).takeLast(KEEP)
            save(conv, _messages.value)
            publishToWatch(app)
        } else {
            save(conv, withContext(Dispatchers.IO) { conv.store.load() } + lines)
        }
        conv.uid?.let { uid -> lines.forEach { ChatCloud.append(uid, it) } }
    }

    /** 폰 파일에 저장 (최대 1MB라 메인 스레드 밖에서). 실패해도 대화는 막지 않는다 */
    private suspend fun save(conv: Conversation, lines: List<ChatMessage>) {
        withContext(Dispatchers.IO) { runCatching { conv.store.save(lines) } }
    }

    /** 폰 채팅(워치에서 한 말 포함)이 알아들은 명령을 로봇카로. 워치 빛 신호도 함께 맞춘다 (#125) */
    private fun sendToCar(context: Context, cmd: RobotCommand): Boolean {
        val json = CarProtocol.withSource(cmd.toJson(), CarProtocol.SOURCE_CHAT, System.currentTimeMillis())
        return PhoneCarCommands.send(context, json) == ForwardResult.SENT
    }

    // ── 지우기·내보내기·워치 ───────────────────────────

    /** 대화 기록을 지운다 (지우기·계정 초기화). 폰과 서버 모두. 처리 중이던 말의 답은 다시 넣지 않는다 */
    @Synchronized
    fun clear(context: Context) {
        current?.let { old ->
            old.cleared = true
            old.store.clear()
            current = Conversation(old.uid, old.store)
            old.uid?.let { uid -> scope.launch { ChatCloud.clear(uid) } }
        }
        _messages.value = listOf(greeting())
        publishToWatch(context)
    }

    /** 채팅 기록을 글자로 (내보내기, #113). 예: 2026-12-02 오전 10:30 [나·워치] 이리 와 */
    fun exportText(petName: String): String {
        val f = SimpleDateFormat("yyyy-MM-dd a h:mm", Locale.KOREA)
        return buildString {
            append("WatchOut 채팅 기록 (").append(f.format(Date())).append(" 내보냄)\n\n")
            _messages.value.forEach { m ->
                val who = if (m.role == ChatRole.USER) (if (m.fromWatch) "나·워치" else "나") else petName
                append(f.format(Date(m.timeMs))).append(" [").append(who).append("] ").append(m.text)
                m.commandLabel?.takeIf { m.role == ChatRole.PET }?.let { append("  (로봇카: ").append(it).append(")") }
                append("\n")
            }
        }
    }

    /** 최근 대화를 워치에 보낸다. 워치가 꺼져 있어도 다음에 켜면 마지막 대화를 받는다 */
    fun publishToWatch(context: Context) {
        val arr = JSONArray()
        _messages.value.takeLast(TO_WATCH).forEach { arr.put(ChatCodec.toJson(it)) }
        WatchBridge.putData(context, WatchLink.PATH_CHAT) { putString(WatchLink.KEY_JSON, arr.toString()) }
    }
}
