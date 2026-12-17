// 워치 ↔ 폰 연결 (Wear OS Data Layer, 규약은 WatchLink).
// PhoneLink: 폰으로 보내기(낙상은 다시 보내기·실패 알림, #215), 폰이 알려 준 상태(로봇카 연결·대화·모드·프로필 사진) 반영,
// 제스처 목록·백업, 앱 여는 알림.
// PhoneLinkListener: 폰이 보낸 데이터·메시지를 받아 알맞은 곳(서비스·빛 신호·등록·채팅)으로 넘긴다 (#42, #110, #113, #125).
package com.watchout.wear.core

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.compose.ui.graphics.asImageBitmap
import androidx.core.content.edit
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import com.watchout.gesture.GestureSummary
import com.watchout.gesture.LinkState
import com.watchout.gesture.WatchLink
import com.watchout.wear.MainActivity

/**
 * 워치 ↔ 폰 연결 (Wear OS Data Layer). 규약은 [WatchLink].
 *
 * - 폰이 알려준 로봇카 연결 상태를 받아 화면에 보여준다. 감지 서비스([WatchOutService])는 로봇카 연결과 상관없이
 *   켜 둔다 (#215, [WatchOutService.sync]). 연결이 끊기면 빛 신호만 끈다 (#242).
 * - 알아들은 명령을 폰에 보낸다([sendToPhone]). 낙상 의심은 닿았는지 확인하고 다시 보낸다([sendReliably]). 폰이 로봇카에 전달한다.
 * - 폰이 시작한 제스처 등록을 [RemoteRegistrar]에 넘기고, 내 제스처 목록을 폰에 올린다.
 * - 폰에서 보낸 "이리 와"·"멈춰"를 듣고 빛 신호를 켜고 끈다 ([WatchLink.MSG_BEACON], #125).
 *
 * Data Layer는 폰 앱과 워치 앱의 applicationId와 서명이 같아야 서로 보인다 (wear/build.gradle.kts 참고).
 */
object PhoneLink {
    private const val TAG = "PhoneLink"
    private const val PREFS = "phone_link"
    private const val KEY_ROLE = "role"
    const val ROLE_GUARDIAN = "guardian"

    // ── 폰으로 보내기 ──

    /** 폰(연결된 모든 노드)에 메시지를 보낸다 */
    fun sendToPhone(context: Context, path: String, text: String) = sendBytesToPhone(context, path, text.toByteArray(Charsets.UTF_8))

    /** 폰에 바이트를 보낸다 (녹음 등, #113). 메시지 하나는 100KB까지. 한 번만 보내고 결과는 보지 않는다 */
    fun sendBytesToPhone(context: Context, path: String, bytes: ByteArray) {
        val app = context.applicationContext
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                if (nodes.isEmpty()) onMain { WatchState.log("⚠ 폰과 연결 안 됨") }
                nodes.forEach { Wearable.getMessageClient(app).sendMessage(it.id, path, bytes) }
            }
            .addOnFailureListener { Log.w(TAG, "폰에 보내지 못함: ${it.message}") }
    }

    /**
     * 꼭 닿아야 하는 메시지(낙상 의심 [WatchLink.MSG_FALL])를 보낸다 (#215). 연결된 폰이 없거나 보내기가 실패하면
     * [retryDelaysMs]만큼 기다렸다가 다시 보낸다. 폰 하나라도 받으면 `onResult(true)`, 끝내 못 보내면 `onResult(false)`.
     * [onResult]는 메인 스레드에서 한 번 불린다.
     *
     * "받았다"는 폰의 Data Layer가 메시지를 받았다는 뜻이다. 폰이 로봇카에 전달했는지는 폰이 [WatchLink.MSG_FALL_RESULT]로
     * 따로 알려 준다 (`delivered:false`, FallCoordinator).
     */
    fun sendReliably(context: Context, path: String, text: String, onResult: (Boolean) -> Unit) {
        val app = context.applicationContext
        val bytes = text.toByteArray(Charsets.UTF_8)
        fun attempt(n: Int) {
            fun retry(why: String) {
                Log.w(TAG, "폰에 못 보냄 ($path, ${n + 1}번째): $why")
                val delay = retryDelaysMs.getOrNull(n) ?: return onResult(false)
                mainHandler.postDelayed({ attempt(n + 1) }, delay)
            }
            Wearable.getNodeClient(app).connectedNodes
                .addOnSuccessListener { nodes ->
                    if (nodes.isEmpty()) return@addOnSuccessListener retry("연결된 폰 없음")
                    val sends = nodes.map { Wearable.getMessageClient(app).sendMessage(it.id, path, bytes) }
                    Tasks.whenAllComplete(sends).addOnCompleteListener {
                        if (sends.any { task -> task.isSuccessful }) onResult(true) else retry("보내기 실패")
                    }
                }
                .addOnFailureListener { retry(it.message ?: "노드 목록 실패") }
        }
        attempt(0)
    }

    private val mainHandler = Handler(Looper.getMainLooper())

    /** 못 보냈을 때 다시 보내기 전 기다리는 시간 (모두 3번 보낸다) */
    private val retryDelaysMs = listOf(1_000L, 2_000L)

    // ── 앱 화면이 열릴 때 ──

    /** 앱 화면이 열릴 때: 폰이 마지막으로 알려준 상태를 읽고, 막혔던 감지 시작을 한다 */
    fun onAppOpened(context: Context) {
        val app = context.applicationContext
        onMain {
            WatchState.role = savedRole(app)
            CollectPauseStore.refresh(app) // 도구 앱이 데이터를 모으는 중인지 화면·알림에 맞춘다 (#236)
        }
        // 로봇카 프로필 사진 (#113)
        Wearable.getDataClient(app).getDataItems(Uri.Builder().scheme("wear").path(WatchLink.PATH_PET_AVATAR).build())
            .addOnSuccessListener { items ->
                val bytes = items.lastOrNull()?.let { DataMapItem.fromDataItem(it).dataMap.getByteArray(WatchLink.KEY_IMAGE) }
                items.release()
                applyPetAvatar(bytes)
            }
        // 꺼져 있던 동안 폰이 보낸 대화를 읽는다 (#113)
        Wearable.getDataClient(app).getDataItems(Uri.Builder().scheme("wear").path(WatchLink.PATH_CHAT).build())
            .addOnSuccessListener { items ->
                val text = items.lastOrNull()?.let { DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON) }
                items.release()
                text?.let(::applyChat)
            }
        loadStatus(app)
        // 감지 서비스가 꺼져 있으면(백그라운드라 막혔거나 죽었으면) 화면이 열린 지금 켠다 (#215)
        onMain { WatchOutService.sync(app) }
        publishGestures(app)
    }

    /**
     * 폰이 마지막으로 알려 준 로봇카 연결 상태를 Data Layer에서 읽어 반영한다.
     * 앱 화면이 열릴 때와 감지 서비스가 켜질 때 부른다. 앱 프로세스가 새로 뜨면 [WatchState.connection]이
     * "연결 안 됨"에서 시작하는데, 이걸 읽지 않으면 연결돼 있어도 "이리 와" 빛 신호를 켜지 않는다 (#242).
     */
    fun loadStatus(context: Context) {
        val app = context.applicationContext
        val uri = Uri.Builder().scheme("wear").path(WatchLink.PATH_STATUS).build()
        Wearable.getDataClient(app).getDataItems(uri).addOnSuccessListener { items ->
            val last = items.lastOrNull()
            val text = last?.let { DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON) }
            items.release()
            text?.let { applyStatus(app, it) }
        }
    }

    // ── 폰이 알려 준 것 반영 (바인더 스레드에서도 불린다) ──

    /** 폰이 알려준 로봇카 상태를 화면에 반영한다. 감지 서비스는 로봇카 연결과 상관없이 켜 둔다 (#215) */
    fun applyStatus(context: Context, json: String) {
        val status = WatchLink.parseStatus(json) ?: return
        onMain {
            val before = WatchState.connection
            WatchState.connection = when (status.state) {
                LinkState.OFF -> WatchState.Connection.OFF
                LinkState.CONNECTING -> WatchState.Connection.CONNECTING
                LinkState.CONNECTED -> WatchState.Connection.CONNECTED
                LinkState.ERROR -> WatchState.Connection.ERROR
            }
            WatchState.carName = status.carName
            val wasAtOwner = WatchState.carAtOwner
            WatchState.carAtOwner = status.state == LinkState.CONNECTED && status.carAtOwner // #297
            // 로봇카가 주인 앞에 오면 빛 신호를 끈다 (어떤 명령으로 켰든, #297)
            Beacon.onCarAtOwner(context, WatchState.carAtOwner, wasAtOwner)
            WatchState.connectionMessage = status.message
            WatchState.carStatus = if (status.state == LinkState.CONNECTED) status.message else ""
            // 로봇카가 "이리 와"로 왔다가 멈추면 워치 빛 신호를 끈다 (#105).
            // 폰이 로봇카 연결을 끊으면 바로, 끊긴 채 10초가 지나면 끈다. 로봇카가 빛을 찾으러 올 수 없다 (#215·#242)
            Beacon.onCarLink(context, status.state, status.carState)
            if (before != WatchState.connection) {
                WatchState.log(if (status.state == LinkState.OFF) "⏹ 로봇카 연결 끊김" else "🔗 ${status.carName} ${status.state.label}")
            }
            // 로봇카가 끊겨도 낙상 감지는 끄지 않는다 (#215). 보호자 워치·감지 꺼짐 판단은 sync가 한다
            WatchOutService.sync(context)
        }
    }

    /** 폰이 보낸 최근 대화 (#113). 모양은 폰과 같이 쓰는 [WatchLink.parseChatList] (#215) */
    fun applyChat(json: String) {
        val lines = WatchLink.parseChatList(json) ?: return
        onMain {
            WatchState.chat = lines
            WatchState.chatPending = null
        }
    }

    /** 폰이 보낸 로봇카 프로필 사진 (#113). 빈 배열이면 기본 그림 */
    fun applyPetAvatar(bytes: ByteArray?) {
        val image = bytes?.takeIf { it.isNotEmpty() }?.let {
            BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap()
        }
        onMain { WatchState.petAvatar = image }
    }

    /** 폰 앱 모드 (#113). 보호자 모드면 감지를 끄고 안내만 보여준다 */
    fun applyRole(context: Context, role: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putString(KEY_ROLE, role) }
        onMain {
            WatchState.role = role
            WatchOutService.sync(context) // 보호자 모드면 끄고, 본인 모드로 바뀌면 다시 켠다
        }
    }

    fun savedRole(context: Context): String =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_ROLE, "").orEmpty()

    /** 이 워치와 짝인 폰이 보호자 모드인가 (보호자 폰에 찬 워치는 낙상 감지를 하지 않는다) */
    fun isGuardian(context: Context) = savedRole(context) == ROLE_GUARDIAN

    // ── 내 제스처 목록·백업 (#110) ──

    /** 내 제스처 목록을 폰에 올린다 (폰 화면의 목록) */
    fun publishGestures(context: Context) {
        val list = CustomGestureStore(context).load().map { GestureSummary(it.id, it.name, it.command, it.templates.size) }
        val request = PutDataMapRequest.create(WatchLink.PATH_GESTURES).apply {
            dataMap.putString(WatchLink.KEY_JSON, WatchLink.gestureList(list))
            dataMap.putLong("ts", System.currentTimeMillis()) // 내용이 같아도 다시 전달되게
        }.asPutDataRequest().setUrgent()
        Wearable.getDataClient(context.applicationContext).putDataItem(request)
    }

    /** 폰이 백업하려고 제스처 전체를 달라고 했다 (#110) */
    fun exportGestures(context: Context) {
        val json = CustomGestureStore(context).exportJson()
        val body = if (json.toByteArray().size > WatchLink.MAX_GESTURES_BYTES) WatchLink.GESTURES_TOO_BIG else json
        sendToPhone(context, WatchLink.MSG_GESTURES_DATA, body)
    }

    /** 폰이 백업에서 불러온 제스처(또는 초기화 "[]")를 보냈다 (#110) */
    fun importGestures(context: Context, json: String) {
        val count = CustomGestureStore(context).importJson(json) ?: return
        publishGestures(context)
        // 바인더 스레드에서 불린다. WatchState는 메인에서만 바꾼다
        onMain {
            WatchState.gesturesVersion++
            WatchState.log(if (count == 0) "🗑 제스처 모두 지움 (폰 초기화)" else "📥 제스처 ${count}개 불러옴 (폰 백업)")
        }
    }

    // ── 앱 여는 알림 ──

    /**
     * 앱을 여는 알림. [fullScreen]이면 화면이 꺼져 있어도 앱 화면을 바로 띄운다 (권한이 없으면 알림으로).
     * 저절로 사라지지 않는다. 지울 때는 [cancelNotification].
     * [alertOnce]면 같은 번호의 알림이 떠 있는 동안 다시 올려도 소리·진동을 내지 않는다 (#259: "감지가 꺼져 있어요"가
     * 로봇카 상태가 올 때마다 다시 올라와 진동하던 문제).
     */
    fun notify(context: Context, id: Int, title: String, text: String, fullScreen: Boolean = false, alertOnce: Boolean = false) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(Notifications.CH_PHONE, "폰에서 온 알림", NotificationManager.IMPORTANCE_HIGH))
        val open = PendingIntent.getActivity(
            context, id, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val b = Notification.Builder(context, Notifications.CH_PHONE)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setOnlyAlertOnce(alertOnce)
        if (fullScreen) b.setFullScreenIntent(open, true)
        nm.notify(id, b.build())
    }

    fun cancelNotification(context: Context, id: Int) =
        context.getSystemService(NotificationManager::class.java).cancel(id)
}

/** 폰이 보낸 것을 받는다. 앱 화면이 닫혀 있어도 시스템(구글 플레이 서비스)이 깨워서 알려준다 */
class PhoneLinkListener : WearableListenerService() {
    override fun onDataChanged(events: DataEventBuffer) {
        for (event in events) {
            if (event.type != DataEvent.TYPE_CHANGED) continue
            if (event.dataItem.uri.path == WatchLink.PATH_PET_AVATAR) {
                PhoneLink.applyPetAvatar(DataMapItem.fromDataItem(event.dataItem).dataMap.getByteArray(WatchLink.KEY_IMAGE))
                continue
            }
            val json = DataMapItem.fromDataItem(event.dataItem).dataMap.getString(WatchLink.KEY_JSON) ?: continue
            when (event.dataItem.uri.path) {
                WatchLink.PATH_STATUS -> PhoneLink.applyStatus(applicationContext, json)
                WatchLink.PATH_CHAT -> PhoneLink.applyChat(json)
                WatchLink.PATH_ROLE -> PhoneLink.applyRole(applicationContext, json)
            }
        }
    }

    override fun onMessageReceived(event: MessageEvent) {
        val text = String(event.data, Charsets.UTF_8)
        when (event.path) {
            WatchLink.MSG_FALL_RESULT -> WatchOutService.fallResult(applicationContext, text)
            WatchLink.MSG_REG -> WatchLink.parseRegRequest(text)?.let { RemoteRegistrar.handle(applicationContext, it) }
            WatchLink.MSG_GESTURES_EXPORT -> PhoneLink.exportGestures(applicationContext)
            WatchLink.MSG_VOICE_TEXT -> onMain {
                // 받아쓴 글이 오면 확인 단계로 (못 알아들었으면 처음으로)
                if (WatchState.voicePhase == VoicePhase.TRANSCRIBING) {
                    WatchState.voiceDraft = text.takeIf { it.isNotBlank() }
                    WatchState.voicePhase = if (text.isBlank()) VoicePhase.IDLE else VoicePhase.CONFIRM
                }
            }
            WatchLink.MSG_GESTURES_IMPORT -> PhoneLink.importGestures(applicationContext, text)
            // 폰(채팅·버튼)이 로봇카에 명령을 보냈다 (#125). 워치에서 보낼 때와 같은 규칙으로 빛을 켜고 끈다.
            // 그래서 로봇카가 도착하면 끄기(#105, applyStatus → Beacon.onCarLink)도 그대로 동작한다
            WatchLink.MSG_BEACON -> WatchLink.parseBeaconNotice(text)?.let { Beacon.onPhoneCommand(applicationContext, it) }
            // 워치가 보낸 명령을 폰이 막았다 (#300: 로봇카가 일하는 중·물어와 중·같은 명령 되풀이 등).
            // 빛을 되돌리고, 짧은 진동 두 번 + 기록으로 "안 갔다"를 알린다
            WatchLink.MSG_CMD_BLOCKED -> WatchLink.parseCmdBlocked(text)?.let { blocked ->
                val app = applicationContext
                Beacon.onPhoneBlocked(app, blocked.cmd)
                onMain {
                    Haptics.pulse(app, longArrayOf(0, 60, 100, 60))
                    WatchState.log("⏳ ${blocked.why.ifEmpty { "폰이 로봇카로 보내지 않았어요" }}")
                }
            }
            // 개발자 모드: 폰에서 누른 "갤럭시 낙상 알림 흉내" (#141)
            WatchLink.MSG_SAMSUNG_SIM -> WatchLink.parseSamsungSim(text)?.let { SamsungFallSim.start(applicationContext, it) }
        }
    }
}
