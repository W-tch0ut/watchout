// 폰 → 워치로 보내는 유일한 길 (Wear OS Data Layer) (#105·#113).
// send(한 번 보내는 메시지), putData(마지막 값을 남기는 데이터), 역할·로봇카 연결 상태 올리기.
package com.watchout.mobile.car

import android.content.Context
import com.google.android.gms.wearable.DataMap
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.watchout.gesture.WatchLink
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

/**
 * 폰 → 워치로 보내는 유일한 길 (서비스·리스너·화면이 함께 쓴다). 경로·키는 [WatchLink].
 * - [send]: 지금 연결된 워치에 한 번 보내는 메시지 (워치가 꺼져 있으면 사라진다)
 * - [putData]: 마지막 값을 남겨 두는 데이터 (워치가 꺼져 있어도 다음에 켜면 받는다)
 */
object WatchBridge {
    // 기다리지 않고 보낼 때 (리스너 서비스처럼 코루틴이 없는 곳)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** [send]를 기다리지 않고 보낸다 */
    fun sendAsync(context: Context, path: String, text: String) {
        val app = context.applicationContext
        scope.launch { send(app, path, text) }
    }

    /** 연결된 워치 모두에 메시지. 받은 워치가 하나라도 있으면 true */
    suspend fun send(context: Context, path: String, text: String): Boolean = runCatching {
        val nodes = Wearable.getNodeClient(context).connectedNodes.await()
        val client = Wearable.getMessageClient(context)
        nodes.map { client.sendMessage(it.id, path, text.toByteArray(Charsets.UTF_8)) }.forEach { it.await() }
        nodes.isNotEmpty()
    }.getOrDefault(false)

    /** [path]에 마지막 값을 남긴다 (바로 보내기 요청). [fill]에서 값을 채운다 */
    fun putData(context: Context, path: String, fill: DataMap.() -> Unit) {
        val request = PutDataMapRequest.create(path).apply { dataMap.fill() }.asPutDataRequest().setUrgent()
        Wearable.getDataClient(context.applicationContext).putDataItem(request)
    }

    /** 폰 앱 모드를 워치에 알린다 (#113). 보호자 모드면 워치는 감지를 끄고 안내만 보여준다 */
    fun publishRole(context: Context, role: String) =
        putData(context, WatchLink.PATH_ROLE) { putString(WatchLink.KEY_JSON, role) }

    /** 로봇카 연결 상태를 워치에 알린다. 로봇카 state(`carState`)도 실어 워치가 도착을 알게 한다 (#105) */
    fun publishStatus(context: Context, state: CarLinkState) {
        val json = WatchLink.status(
            state.state, state.car?.name, state.message, System.currentTimeMillis(), state.carState,
            carAtOwner = state.carAtOwner, // 주인 앞이면 워치가 가져와·물어와 빛을 켜지 않는다 (#297)
        )
        putData(context, WatchLink.PATH_STATUS) { putString(WatchLink.KEY_JSON, json) }
    }
}
