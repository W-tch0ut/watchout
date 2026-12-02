package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File

/**
 * 펫 채팅 기록을 폰 안(앱 전용 저장소)에 저장한다 (#113). 앱을 껐다 켜도 대화가 남게.
 *
 * - 최근 [KEEP]줄까지 남긴다 (카카오톡처럼 오래).
 * - 서버로 보내지 않고, 앱 백업·기기 이전에서도 빠진다(allowBackup=false).
 * - 계정 초기화([clear])하면 지운다.
 */
class ChatStore(private val file: File) {

    fun load(): List<ChatMessage> = try {
        if (!file.exists()) {
            emptyList()
        } else {
            val arr = JSONArray(file.readText())
            (0 until arr.length()).map { i ->
                val o = arr.getJSONObject(i)
                ChatMessage(
                    role = if (o.optString("r") == "u") ChatRole.USER else ChatRole.PET,
                    text = o.optString("t"),
                    timeMs = o.optLong("ts"),
                    commandLabel = if (o.isNull("c")) null else o.optString("c"),
                    fromWatch = o.optBoolean("w"),
                )
            }
        }
    } catch (_: JSONException) {
        emptyList() // 파일이 깨졌으면 새로 시작
    }

    fun save(messages: List<ChatMessage>) {
        val arr = JSONArray()
        messages.takeLast(KEEP).forEach { m ->
            arr.put(
                JSONObject()
                    .put("r", if (m.role == ChatRole.USER) "u" else "p")
                    .put("t", m.text)
                    .put("ts", m.timeMs)
                    .put("c", m.commandLabel ?: JSONObject.NULL)
                    .put("w", m.fromWatch),
            )
        }
        file.writeText(arr.toString())
    }

    fun clear() {
        file.delete()
    }

    companion object {
        /** 카카오톡처럼 오래 남긴다. 5000줄이면 파일은 1MB 안팎 */
        const val KEEP = 5_000
        const val FILE_NAME = "pet_chat.json"
    }
}
