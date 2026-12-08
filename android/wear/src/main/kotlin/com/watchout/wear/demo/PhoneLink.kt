// 워치 ↔ 폰 연결 (Wear OS Data Layer, 규약은 WatchLink).
// PhoneLink: 폰으로 보내기, 폰이 알려 준 상태(로봇카 연결·대화·모드·프로필 사진) 반영, 제스처 목록·백업, 앱 여는 알림.
// PhoneLinkListener: 폰이 보낸 데이터·메시지를 받아 알맞은 곳(서비스·빛 신호·등록·채팅)으로 넘긴다 (#42, #110, #113, #125).
package com.watchout.wear.demo

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.net.Uri
import android.util.Log
import androidx.compose.ui.graphics.asImageBitmap
import androidx.core.content.edit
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
import org.json.JSONArray

/**
 * 워치 ↔ 폰 연결 (Wear OS Data Layer). 규약은 [WatchLink].
 *
 * - 폰이 알려준 로봇카 연결 상태를 받아 화면에 보여주고, 연결되면 감지 서비스([WatchOutService])를 켠다.
 * - 알아들은 명령·낙상 의심을 폰에 보낸다([sendToPhone]). 폰이 로봇카에 전달한다.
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

    /** 감지 서비스를 켜야 하는데 백그라운드라 막혀서 못 켰다 (앱을 열면 켠다) */
    @Volatile
    private var startPending = false

    // ── 폰으로 보내기 ──

    /** 폰(연결된 모든 노드)에 메시지를 보낸다 */
    fun sendToPhone(context: Context, path: String, text: String) = sendBytesToPhone(context, path, text.toByteArray(Charsets.UTF_8))

    /** 폰에 바이트를 보낸다 (녹음 등, #113). 메시지 하나는 100KB까지 */
    fun sendBytesToPhone(context: Context, path: String, bytes: ByteArray) {
        val app = context.applicationContext
        Wearable.getNodeClient(app).connectedNodes
            .addOnSuccessListener { nodes ->
                if (nodes.isEmpty()) onMain { DemoState.log("⚠ 폰과 연결 안 됨") }
                nodes.forEach { Wearable.getMessageClient(app).sendMessage(it.id, path, bytes) }
            }
            .addOnFailureListener { Log.w(TAG, "폰에 보내지 못함: ${it.message}") }
    }

    // ── 앱 화면이 열릴 때 ──

    /** 앱 화면이 열릴 때: 폰이 마지막으로 알려준 상태를 읽고, 막혔던 감지 시작을 한다 */
    fun onAppOpened(context: Context) {
        val app = context.applicationContext
        onMain { DemoState.role = savedRole(app) }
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
        val uri = Uri.Builder().scheme("wear").path(WatchLink.PATH_STATUS).build()
        Wearable.getDataClient(app).getDataItems(uri).addOnSuccessListener { items ->
            val last = items.lastOrNull()
            val text = last?.let { DataMapItem.fromDataItem(it).dataMap.getString(WatchLink.KEY_JSON) }
            items.release()
            text?.let { applyStatus(app, it) }
        }
        if (startPending) {
            startPending = false
            runCatching { WatchOutService.start(app) }
            cancelNotification(app, Notifications.ID_PENDING)
        }
        publishGestures(app)
    }

    // ── 폰이 알려 준 것 반영 (바인더 스레드에서도 불린다) ──

    /** 폰이 알려준 로봇카 상태를 화면에 반영하고, 감지 서비스를 켜거나 끈다 */
    fun applyStatus(context: Context, json: String) {
        val status = WatchLink.parseStatus(json) ?: return
        onMain {
            val before = DemoState.connection
            DemoState.connection = when (status.state) {
                LinkState.OFF -> DemoState.Connection.OFF
                LinkState.CONNECTING -> DemoState.Connection.CONNECTING
                LinkState.CONNECTED -> DemoState.Connection.CONNECTED
                LinkState.ERROR -> DemoState.Connection.ERROR
            }
            DemoState.carName = status.carName
            DemoState.connectionMessage = status.message
            DemoState.carStatus = if (status.state == LinkState.CONNECTED) status.message else ""
            // 로봇카가 "이리 와"로 왔다가 멈추면 워치 빛 신호를 끈다 (#105)
            Beacon.onCarState(context, status.carState)
            if (before != DemoState.connection) {
                DemoState.log(if (status.state == LinkState.OFF) "⏹ 로봇카 연결 끊김" else "🔗 ${status.carName} ${status.state.label}")
            }
            when (status.state) {
                LinkState.OFF -> WatchOutService.stop(context)
                // 보호자 폰에 찬 워치는 감지를 하지 않는다 (#113)
                LinkState.CONNECTED -> if (!isGuardian(context)) startService(context)
                else -> Unit // 연결 중·잠깐 끊김: 켜져 있으면 그대로 둔다
            }
        }
    }

    /** 폰이 보낸 최근 대화 (#113) */
    fun applyChat(json: String) {
        val lines = runCatching {
            val arr = JSONArray(json)
            (0 until arr.length()).map { i ->
                val o = arr.getJSONObject(i)
                ChatLine(
                    user = o.optString("r") == "u",
                    text = o.optString("t"),
                    command = if (o.isNull("c")) null else o.optString("c"),
                    fromWatch = o.optBoolean("w"),
                    timeMs = o.optLong("ts"),
                )
            }
        }.getOrNull() ?: return
        onMain {
            DemoState.chat = lines
            DemoState.chatPending = null
        }
    }

    /** 폰이 보낸 로봇카 프로필 사진 (#113). 빈 배열이면 기본 그림 */
    fun applyPetAvatar(bytes: ByteArray?) {
        val image = bytes?.takeIf { it.isNotEmpty() }?.let {
            BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap()
        }
        onMain { DemoState.petAvatar = image }
    }

    /** 폰 앱 모드 (#113). 보호자 모드면 감지를 끄고 안내만 보여준다 */
    fun applyRole(context: Context, role: String) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putString(KEY_ROLE, role) }
        onMain { DemoState.role = role }
        if (role == ROLE_GUARDIAN) WatchOutService.stop(context)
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
        // 바인더 스레드에서 불린다. DemoState는 메인에서만 바꾼다
        onMain {
            DemoState.gesturesVersion++
            DemoState.log(if (count == 0) "🗑 제스처 모두 지움 (폰 초기화)" else "📥 제스처 ${count}개 불러옴 (폰 백업)")
        }
    }

    // ── 앱 여는 알림 ──

    /**
     * 앱을 여는 알림. [fullScreen]이면 화면이 꺼져 있어도 앱 화면을 바로 띄운다 (권한이 없으면 알림으로).
     * 저절로 사라지지 않는다. 지울 때는 [cancelNotification].
     */
    fun notify(context: Context, id: Int, title: String, text: String, fullScreen: Boolean = false) {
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
        if (fullScreen) b.setFullScreenIntent(open, true)
        nm.notify(id, b.build())
    }

    fun cancelNotification(context: Context, id: Int) =
        context.getSystemService(NotificationManager::class.java).cancel(id)

    // ── 내부 도움 함수 ──

    private fun startService(context: Context) {
        try {
            WatchOutService.start(context)
        } catch (e: IllegalStateException) {
            // 안드로이드 12+는 앱이 화면에 없을 때 포그라운드 서비스를 못 띄우게 막을 수 있다.
            // 그러면 "눌러서 시작" 알림을 띄우고, 앱을 열면 시작한다.
            Log.w(TAG, "백그라운드에서 감지 시작이 막힘: ${e.message}")
            startPending = true
            notify(context, Notifications.ID_PENDING, "로봇카 연결됨", "눌러서 제스처·낙상 감지를 켜 주세요")
        }
    }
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
                if (DemoState.voicePhase == VoicePhase.TRANSCRIBING) {
                    DemoState.voiceDraft = text.takeIf { it.isNotBlank() }
                    DemoState.voicePhase = if (text.isBlank()) VoicePhase.IDLE else VoicePhase.CONFIRM
                }
            }
            WatchLink.MSG_GESTURES_IMPORT -> PhoneLink.importGestures(applicationContext, text)
            // 폰(채팅·버튼)이 로봇카에 명령을 보냈다 (#125). 워치에서 보낼 때와 같은 규칙으로 빛을 켜고 끈다.
            // 그래서 로봇카가 도착하면 끄기(#105, applyStatus → Beacon.onCarState)도 그대로 동작한다
            WatchLink.MSG_BEACON -> WatchLink.parseBeaconNotice(text)?.let { Beacon.onCommandSent(applicationContext, it) }
            // 개발자 모드: 폰에서 누른 "갤럭시 낙상 알림 흉내" (#141)
            WatchLink.MSG_SAMSUNG_SIM -> WatchLink.parseSamsungSim(text)?.let { SamsungFallSim.start(applicationContext, it) }
        }
    }
}
