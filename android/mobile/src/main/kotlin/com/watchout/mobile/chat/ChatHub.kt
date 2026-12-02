package com.watchout.mobile.chat

import android.content.Context
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.firebase.functions.FirebaseFunctions
import com.watchout.command.ChatEngine
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import com.watchout.command.PetAnswer
import com.watchout.command.PetBrain
import com.watchout.command.RobotCommand
import com.watchout.command.fromWire
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.WatchLink
import com.watchout.mobile.car.CarConnectionService
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.ForwardResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.tasks.await
import org.json.JSONArray
import org.json.JSONObject

/**
 * 💬 펫 채팅의 대화방 (#113). 폰 화면과 워치(폰을 거쳐)가 같은 대화를 본다.
 *
 * - 폰 채팅 탭에서 말하거나, 워치가 [WatchLink.MSG_CHAT]으로 보내면 [say]가 처리한다.
 * - 처리는 [ChatEngine]: 낱말 해석기 → 못 알아들으면 서버 AI([CloudPetBrain]) → 로봇카로 명령.
 * - 최근 대화는 워치에도 보낸다([WatchLink.PATH_CHAT]).
 * - 대화는 폰 안에 저장해서 앱을 껐다 켜도 남는다([ChatStore]). 서버에는 저장하지 않는다.
 */
object ChatHub {
    private const val KEEP = ChatStore.KEEP
    private const val TO_WATCH = 12

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val lock = Mutex()
    private fun greeting() =
        ChatMessage(ChatRole.PET, "안녕하세요, 멍멍이예요. '이리 와', '휴대폰 가져다줘'처럼 편하게 말해 주세요.", System.currentTimeMillis())

    private val _messages = MutableStateFlow(listOf(greeting()))
    private var store: ChatStore? = null

    /** 저장해 둔 대화를 읽는다. 앱이 켜질 때 한 번 ([com.watchout.mobile.WatchOutApp]) */
    fun load(context: Context) {
        if (store != null) return
        val s = ChatStore(java.io.File(context.applicationContext.filesDir, ChatStore.FILE_NAME))
        store = s
        val saved = s.load()
        if (saved.isNotEmpty()) {
            _messages.value = saved
        } else {
            restoreFromWatchCopy(context.applicationContext)
        }
    }

    /**
     * 폰에 기록이 없으면(앱을 새로 깔았거나 예전 버전), 워치에 보내 뒀던 최근 대화(Data Layer)를 읽어 채운다.
     * 워치에 보이는 대화가 폰에는 없는 일이 없게 (#113).
     */
    private fun restoreFromWatchCopy(app: Context) {
        val uri = android.net.Uri.Builder().scheme("wear").path(WatchLink.PATH_CHAT).build()
        Wearable.getDataClient(app).getDataItems(uri).addOnSuccessListener { items ->
            val text = items.lastOrNull()?.let {
                com.google.android.gms.wearable.DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON)
            }
            items.release()
            val lines = text?.let(::parseWatchCopy).orEmpty()
            if (lines.isEmpty()) return@addOnSuccessListener
            scope.launch {
                lock.withLock {
                    if (_messages.value.size > 1) return@withLock // 그사이 새 대화가 생겼으면 건드리지 않는다
                    _messages.value = lines
                    runCatching { store?.save(lines) }
                }
            }
        }
    }

    private fun parseWatchCopy(json: String): List<ChatMessage> = runCatching {
        val arr = JSONArray(json)
        val now = System.currentTimeMillis()
        (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            ChatMessage(
                role = if (o.optString("r") == "u") ChatRole.USER else ChatRole.PET,
                text = o.optString("t"),
                timeMs = now,
                commandLabel = if (o.isNull("c")) null else o.optString("c"),
                fromWatch = o.optBoolean("w"),
            )
        }
    }.getOrDefault(emptyList())

    /** 채팅 기록을 글자로 (내보내기, #113). 예: 2026-12-02 오전 10:30 [나·워치] 이리 와 */
    fun exportText(petName: String): String {
        val f = java.text.SimpleDateFormat("yyyy-MM-dd a h:mm", java.util.Locale.KOREA)
        return buildString {
            append("WatchOut 채팅 기록 (").append(f.format(java.util.Date())).append(" 내보냄)\n\n")
            _messages.value.forEach { m ->
                val who = if (m.role == ChatRole.USER) (if (m.fromWatch) "나·워치" else "나") else petName
                append(f.format(java.util.Date(m.timeMs))).append(" [").append(who).append("] ").append(m.text)
                m.commandLabel?.takeIf { m.role == ChatRole.PET }?.let { append("  (로봇카: ").append(it).append(")") }
                append("\n")
            }
        }
    }

    /** 대화 기록을 지운다 (계정 초기화) */
    fun clear(context: Context) {
        load(context)
        store?.clear()
        _messages.value = listOf(greeting())
        publishToWatch(context)
    }
    val messages: StateFlow<List<ChatMessage>> = _messages.asStateFlow()

    /** 지금 펫이 생각 중인가 (서버에 묻는 중) */
    val thinking = MutableStateFlow(false)

    private var engine: ChatEngine? = null

    private fun engine(context: Context) = engine ?: ChatEngine(
        brain = CloudPetBrain(),
        send = { cmd -> sendToCar(cmd) },
    ).also { engine = it }

    /** 보호자 모드: 말은 서버를 거쳐 환자 폰에 묻는다 (#113). 환자 모드면 null */
    data class RemoteTarget(val patientUid: String, val guardianUid: String, val guardianName: String)

    @Volatile
    var remote: RemoteTarget? = null

    /** 기록만 남기는 한 줄 (예: "보호자 OO님이 로봇카로 상태를 확인했어요.") */
    fun addLog(context: Context, text: String) {
        val app = context.applicationContext
        scope.launch {
            lock.withLock {
                _messages.value = (_messages.value + ChatMessage(ChatRole.PET, text, System.currentTimeMillis())).takeLast(KEEP)
                load(app)
                runCatching { store?.save(_messages.value) }
                publishToWatch(app)
            }
        }
    }

    fun say(context: Context, text: String, fromWatch: Boolean = false) {
        val app = context.applicationContext
        remote?.let { target ->
            sayToPatient(app, target, text)
            return
        }
        scope.launch {
            lock.withLock {
                thinking.value = true
                try {
                    val lines = engine(app).handle(text, _messages.value, fromWatch)
                    if (lines.isEmpty()) return@withLock
                    _messages.value = (_messages.value + lines).takeLast(KEEP)
                    load(app)
                    runCatching { store?.save(_messages.value) } // 저장 실패는 대화를 막지 않는다
                    lines.firstOrNull { it.commandLabel != null }?.let {
                        CarHub.log("💬 ${if (fromWatch) "워치" else "채팅"} → ${it.commandLabel}")
                    }
                    publishToWatch(app)
                } finally {
                    thinking.value = false
                }
            }
        }
    }

    /** 지금 녹음을 글자로 바꾸는 중인가 */
    val listening = MutableStateFlow(false)

    private val transcriber by lazy { CloudTranscriber() }

    /**
     * 녹음한 말(m4a) → 서버 음성 인식 → 글자 → [say] (#113).
     * 녹음은 서버(OpenAI)로 가서 글자로만 돌아온다. 폰·서버 어디에도 저장하지 않는다.
     */
    fun hear(context: Context, audio: ByteArray, fromWatch: Boolean = false) {
        val app = context.applicationContext
        scope.launch {
            listening.value = true
            val text = try {
                transcriber.transcribe(audio)
            } catch (_: Exception) {
                null
            } finally {
                listening.value = false
            }
            if (text.isNullOrBlank()) {
                lock.withLock {
                    _messages.value = (_messages.value + ChatMessage(ChatRole.PET, "잘 못 들었어요. 다시 말해 주세요.", System.currentTimeMillis())).takeLast(KEEP)
                    publishToWatch(app)
                }
            } else {
                say(app, text, fromWatch)
            }
        }
    }

    /** 워치가 받아쓰기만 부탁했다 → 글자를 워치에 돌려준다. 워치가 확인한 뒤 보낸다 (#113) */
    fun transcribeForWatch(context: Context, audio: ByteArray) {
        val app = context.applicationContext
        scope.launch {
            val text = runCatching { transcriber.transcribe(audio) }.getOrNull().orEmpty()
            com.watchout.mobile.car.WatchBridge.send(app, WatchLink.MSG_VOICE_TEXT, text)
        }
    }

    /** 보호자 모드: 환자 폰에 묻고, 답(로봇카가 본 상태)을 대화에 넣는다 */
    private fun sayToPatient(app: Context, target: RemoteTarget, text: String) {
        val said = text.trim().take(200)
        if (said.isEmpty()) return
        scope.launch {
            lock.withLock {
                thinking.value = true
                _messages.value = (_messages.value + ChatMessage(ChatRole.USER, said, System.currentTimeMillis())).takeLast(KEEP)
                val reply = try {
                    GuardianRelay.ask(target.patientUid, target.guardianUid, target.guardianName, said)
                } catch (_: Exception) {
                    null
                } finally {
                    thinking.value = false
                }
                val answer = reply ?: "가족 폰이 꺼져 있거나 앱이 닫혀 있어서 대답을 받지 못했어요. 잠시 뒤 다시 물어봐 주세요."
                _messages.value = (_messages.value + ChatMessage(ChatRole.PET, answer, System.currentTimeMillis())).takeLast(KEEP)
                load(app)
                runCatching { store?.save(_messages.value) }
            }
        }
    }

    private fun sendToCar(cmd: RobotCommand): Boolean {
        val json = CarProtocol.withSource(cmd.toJson(), "chat", System.currentTimeMillis())
        return CarConnectionService.forwardCommand(json) == ForwardResult.SENT
    }

    /** 최근 대화를 워치에 보낸다. 워치가 꺼져 있어도 다음에 켜면 마지막 대화를 받는다 */
    fun publishToWatch(context: Context) {
        val arr = JSONArray()
        _messages.value.takeLast(TO_WATCH).forEach { m ->
            arr.put(
                JSONObject()
                    .put("r", if (m.role == ChatRole.USER) "u" else "p")
                    .put("t", m.text)
                    .put("c", m.commandLabel ?: JSONObject.NULL)
                    .put("w", m.fromWatch)
                    .put("ts", m.timeMs),
            )
        }
        val request = PutDataMapRequest.create(WatchLink.PATH_CHAT).apply {
            dataMap.putString(WatchLink.KEY_JSON, arr.toString())
        }.asPutDataRequest().setUrgent()
        Wearable.getDataClient(context.applicationContext).putDataItem(request)
    }
}

/**
 * 서버 함수 petChat(firebase/functions/petChat.js → OpenAI)에 묻는다. 로그인해 있어야 한다.
 * 받은 명령은 [RobotCommand.fromWire]로 다시 검사한다 (서버 AI를 그대로 믿지 않는다).
 */
class CloudPetBrain(region: String = "asia-northeast3") : PetBrain {
    private val functions = FirebaseFunctions.getInstance(region)

    override suspend fun ask(text: String, history: List<ChatMessage>): PetAnswer {
        val request = mapOf(
            "text" to text,
            "history" to history.map { mapOf("role" to if (it.role == ChatRole.USER) "user" else "pet", "text" to it.text) },
        )
        val data = functions.getHttpsCallable("petChat").call(request).await().getData() as? Map<*, *>
            ?: error("empty answer")
        val reply = (data["reply"] as? String)?.takeIf { it.isNotBlank() } ?: ChatEngine.NOT_UNDERSTOOD
        val command = (data["command"] as? Map<*, *>)
            ?.entries?.associate { (k, v) -> k.toString() to v }
            ?.let { RobotCommand.fromWire(it) }
        return PetAnswer(reply, command)
    }
}

/** 서버 함수 transcribe(firebase/functions → OpenAI gpt-transcribe)로 녹음을 글자로 바꾼다 */
class CloudTranscriber(region: String = "asia-northeast3") {
    private val functions = FirebaseFunctions.getInstance(region)

    suspend fun transcribe(audio: ByteArray): String? {
        val request = mapOf("audio" to android.util.Base64.encodeToString(audio, android.util.Base64.NO_WRAP))
        val data = functions.getHttpsCallable("transcribe").call(request).await().getData() as? Map<*, *>
        return (data?.get("text") as? String)?.trim()
    }
}
