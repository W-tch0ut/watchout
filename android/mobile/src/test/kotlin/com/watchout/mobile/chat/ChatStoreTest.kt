// [ChatStore] 테스트 (#113): 채팅 기록 저장·읽기·최대 줄 수·깨진 파일.

package com.watchout.mobile.chat

import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File

class ChatStoreTest {

    @TempDir
    lateinit var dir: File

    private fun store() = ChatStore(File(dir, ChatStore.FILE_NAME))

    @Test
    fun `저장한 대화를 앱을 다시 켜도 그대로 읽는다`() {
        val chat = listOf(
            ChatMessage(ChatRole.USER, "이리 와", 1L, commandLabel = "이리 와", fromWatch = true),
            ChatMessage(ChatRole.PET, "멍! 지금 갈게요 🐶\n(줄바꿈 \"따옴표\")", 2L, commandLabel = "이리 와"),
            ChatMessage(ChatRole.PET, "안녕", 3L),
        )
        store().save(chat)

        assertEquals(chat, store().load())
    }

    @Test
    fun `아주 많이 쌓이면 가장 오래된 것부터 지운다`() {
        val total = ChatStore.KEEP + 50
        store().save((1..total).map { ChatMessage(ChatRole.USER, "$it", it.toLong()) })

        val loaded = store().load()
        assertEquals(ChatStore.KEEP, loaded.size)
        assertEquals("$total", loaded.last().text)
        assertEquals("51", loaded.first().text)
    }

    @Test
    fun `없거나 깨진 파일은 빈 대화, 지우면 사라진다`() {
        assertTrue(store().load().isEmpty())
        File(dir, ChatStore.FILE_NAME).writeText("{broken")
        assertTrue(store().load().isEmpty())

        store().save(listOf(ChatMessage(ChatRole.USER, "a", 1L)))
        store().clear()
        assertTrue(store().load().isEmpty())
    }
}
