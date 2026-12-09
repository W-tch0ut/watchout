// 펫 채팅 기록을 폰 안 파일(계정별)에 저장·읽기·지우기 (#113).

package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import org.json.JSONArray
import org.json.JSONException
import java.io.File

/**
 * 펫 채팅 기록을 폰 안(앱 전용 저장소)에 저장한다 (#113). 앱을 껐다 켜도 대화가 남게.
 *
 * - 계정마다 파일이 따로 있다 ([ChatHub.useAccount]). 서버에도 같은 대화를 올린다 ([ChatCloudStore]).
 * - 최근 [KEEP]줄까지 남긴다 (카카오톡처럼 오래).
 * - 앱 백업·기기 이전에서는 빠진다(allowBackup=false).
 * - 계정 초기화([clear])하면 지운다.
 */
class ChatStore(private val file: File) {

    fun load(): List<ChatMessage> = try {
        if (!file.exists()) {
            emptyList()
        } else {
            val arr = JSONArray(file.readText())
            (0 until arr.length()).map { i -> ChatCodec.fromJson(arr.getJSONObject(i)) }
        }
    } catch (_: JSONException) {
        emptyList() // 파일이 깨졌으면 새로 시작
    }

    fun save(messages: List<ChatMessage>) {
        val arr = JSONArray()
        messages.takeLast(KEEP).forEach { arr.put(ChatCodec.toJson(it)) }
        file.writeText(arr.toString())
    }

    fun clear() {
        file.delete()
    }

    companion object {
        /** 카카오톡처럼 오래 남긴다. 5000줄이면 파일은 1MB 안팎 */
        const val KEEP = 5_000

        /** 계정 구분 전(예전 버전)의 파일. 로그인하지 않았을 때도 쓴다 */
        const val FILE_NAME = "pet_chat.json"

        fun fileName(uid: String?) = if (uid == null) FILE_NAME else "pet_chat_$uid.json"
    }
}
