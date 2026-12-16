// 💬 펫 채팅 대화방의 앱 전체 입구 (#113): 화면·워치 리스너·푸시가 부르는 곳.
// 두뇌는 ChatRoom(PC에서 시험), 여기서는 앱에 하나인 ChatRoom을 감싸고 안드로이드 부품(워치·파일·서버)을 꽂아 만든다 (#216).

package com.watchout.mobile.chat

import android.content.Context
import android.net.Uri
import android.util.Log
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.watchout.command.ChatMessage
import com.watchout.command.RobotCommand
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.WatchLink
import com.watchout.mobile.activity.ActivityLog
import com.watchout.mobile.activity.ActivityOrigin
import com.watchout.mobile.car.CarHub
import com.watchout.mobile.car.ForwardResult
import com.watchout.mobile.car.WatchCommandLog
import com.watchout.mobile.car.PhoneCarCommands
import com.watchout.mobile.car.WatchBridge
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.tasks.await
import org.json.JSONArray
import java.io.File

/**
 * 💬 펫 채팅의 앱 전체 입구 (#113). 폰 화면과 워치(폰을 거쳐)가 같은 대화를 본다.
 *
 * 하는 일은 모두 [ChatRoom]이 한다 (말 처리·계정별 저장·보호자 질문). 여기는 앱이 켜질 때 [install]된
 * ChatRoom 하나를 화면·워치 리스너·푸시 서비스가 같이 부르게 하는 얇은 입구다 (#216: 전에는 이 object가
 * Firestore·서버 함수를 직접 불러 시험할 수 없었다). 만드는 법은 [create].
 */
object ChatHub {
    @Volatile
    private var room: ChatRoom? = null

    private val r: ChatRoom get() = checkNotNull(room) { "ChatHub.install을 먼저 불러야 해요 (WatchOutApp)" }

    /** 앱이 켜질 때 한 번 ([com.watchout.mobile.WatchOutApp]) */
    fun install(chatRoom: ChatRoom) {
        room = chatRoom
    }

    val messages: StateFlow<List<ChatMessage>> get() = r.messages
    val thinking: StateFlow<Boolean> get() = r.thinking
    val listening: StateFlow<Boolean> get() = r.listening

    /** 보호자 모드면 묻는 곳 ([com.watchout.mobile.session.AccountSession]이 정한다) */
    var remote: RemoteTarget?
        get() = r.remote
        set(value) {
            r.remote = value
        }

    fun useAccount(uid: String?) {
        r.useAccount(uid)
    }

    fun say(text: String, fromWatch: Boolean = false) = r.say(text, fromWatch)
    fun hear(audio: ByteArray, fromWatch: Boolean = false) = r.hear(audio, fromWatch)
    fun transcribeForWatch(audio: ByteArray) = r.transcribeForWatch(audio)
    fun addLog(text: String) = r.addLog(text)

    fun clear() {
        r.clear()
    }

    fun exportText(petName: String): String = r.exportText(petName)

    // ── 안드로이드 부품을 꽂아 만들기 ──

    /**
     * 앱의 [ChatRoom]을 만든다: 폰 파일(계정별), 서버 기록([cloud]), 서버 AI·받아쓰기([caller]),
     * 워치(Data Layer), 로봇카 명령(폰 명령 한 길), 보호자 질문([relay]).
     */
    fun create(context: Context, cloud: ChatCloudStore, caller: CloudCaller, relay: () -> GuardianRelay): ChatRoom {
        val app = context.applicationContext
        val online = { Net.isOnline(app) }
        return ChatRoom(
            cloud = cloud,
            localStore = { uid -> ChatStore(accountFile(app, uid)) },
            watchCopy = { readWatchCopy(app) },
            brain = CloudPetBrain(caller, online),
            transcriber = CloudTranscriber(caller),
            sendToCar = { cmd -> sendToCar(app, cmd) },
            publishToWatch = { lines -> publishToWatch(app, lines) },
            sendVoiceText = { text -> WatchBridge.send(app, WatchLink.MSG_VOICE_TEXT, text) },
            askPatient = { target, text -> relay().ask(target, text) },
            isOnline = online,
            log = CarHub::log,
            scope = CoroutineScope(SupervisorJob() + Dispatchers.Main),
            warn = { Log.w(TAG, it) },
        )
    }

    private const val TAG = "WatchOutChat"

    /** 계정마다 따로인 폰 안 파일. 예전(계정 구분 전) 기록은 처음 로그인한 계정으로 옮긴다 */
    private fun accountFile(app: Context, uid: String?): File {
        val file = File(app.filesDir, ChatStore.fileName(uid))
        val legacy = File(app.filesDir, ChatStore.FILE_NAME)
        if (uid != null && !file.exists() && legacy.exists()) legacy.renameTo(file)
        return file
    }

    /** 워치에 보내 뒀던 최근 대화 (로그인하지 않았을 때 되살리기) */
    private suspend fun readWatchCopy(app: Context): List<ChatMessage> {
        val uri = Uri.Builder().scheme("wear").path(WatchLink.PATH_CHAT).build()
        val items = Wearable.getDataClient(app).getDataItems(uri).await()
        val text = try {
            items.lastOrNull()?.let { DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON) }
        } finally {
            items.release()
        }
        return text?.let(::parseWatchCopy).orEmpty()
    }

    private fun parseWatchCopy(json: String): List<ChatMessage> = runCatching {
        val arr = JSONArray(json)
        val now = System.currentTimeMillis()
        (0 until arr.length()).map { i -> ChatCodec.fromJson(arr.getJSONObject(i), fallbackTs = now) }
    }.getOrDefault(emptyList())

    /** 폰 채팅(워치에서 한 말 포함)이 알아들은 명령을 로봇카로. 워치 빛 신호도 함께 맞춘다 (#125) */
    private fun sendToCar(context: Context, cmd: RobotCommand): Boolean {
        val json = CarProtocol.withSource(cmd.toJson(), CarProtocol.SOURCE_CHAT, System.currentTimeMillis())
        val result = PhoneCarCommands.send(context, json)
        val line = "💬 채팅 → ${WatchCommandLog.labelOf(json)}${result.note}"
        // 못 보냈으면 까닭을 남긴다 (#300: 막혔는데 "연결 안 됨"으로만 보였다). 채팅 글 자체는 남기지 않는다
        if (result != ForwardResult.SENT) CarHub.log(line)
        ActivityLog.record(context, ActivityOrigin.CHAT, line, result == ForwardResult.SENT) // 보호자도 본다 (#302)
        return result == ForwardResult.SENT
    }

    /** 최근 대화를 워치에 보낸다. 워치가 꺼져 있어도 다음에 켜면 마지막 대화를 받는다 */
    private fun publishToWatch(context: Context, lines: List<ChatMessage>) {
        val arr = JSONArray()
        lines.forEach { arr.put(ChatCodec.toJson(it)) }
        WatchBridge.putData(context, WatchLink.PATH_CHAT) { putString(WatchLink.KEY_JSON, arr.toString()) }
    }
}
