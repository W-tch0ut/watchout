// 💬 펫 채팅 탭 화면 (#113): 대화 목록, 글자 입력, 🎤 녹음 → 받아쓰기.

package com.watchout.mobile.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.chat.VoiceRecorder
import kotlinx.coroutines.delay

/**
 * 💬 펫 채팅 탭 (#113). 카카오톡처럼: 로봇카(멍멍이)는 프로필 사진과 함께 왼쪽, 나는 오른쪽, 말풍선 옆에 보낸 시각.
 * 워치에서 한 말은 말풍선 위에 "워치에서 보냄". 답을 기다리는 동안 "생각하는 중" 말풍선.
 *
 * 마이크: 앱이 바로 녹음(음파 표시) → 정지 → 서버 음성 인식(OpenAI gpt-transcribe)으로 글자 → 채팅.
 * 녹음은 저장하지 않는다. 정해진 말은 폰 안에서, 그 밖의 말은 서버 AI가 알아듣는다(인터넷 필요).
 */
@Composable
fun ChatScreen() {
    val context = LocalContext.current
    val messages by ChatHub.messages.collectAsStateWithLifecycle()
    val thinking by ChatHub.thinking.collectAsStateWithLifecycle()
    val listening by ChatHub.listening.collectAsStateWithLifecycle()
    val avatar by PetProfile.image.collectAsStateWithLifecycle()
    val petName by PetProfile.name.collectAsStateWithLifecycle()

    // ── 글자 보내기 ──
    var input by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    fun send(text: String) {
        if (text.isBlank()) return
        ChatHub.say(context, text)
        input = ""
    }

    // 녹음: 마이크 → 녹음(음파) → 정지 → 받아쓰기. 10초가 지나면 저절로 정지
    val recorder = remember { VoiceRecorder(context) }
    var recording by remember { mutableStateOf(false) }
    var seconds by remember { mutableIntStateOf(0) }
    val levels = remember { mutableStateListOf<Float>() }
    var micError by remember { mutableStateOf<String?>(null) }
    fun stopAndSend() {
        recording = false
        val audio = recorder.stop()
        if (audio == null) micError = "너무 짧았어요. 마이크를 누르고 말한 뒤 정지를 눌러 주세요" else ChatHub.hear(context, audio)
    }
    fun startRecording() {
        micError = null
        recording = recorder.start()
        if (!recording) micError = "마이크를 쓸 수 없어요"
    }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) startRecording() else micError = "마이크 권한이 있어야 말로 할 수 있어요"
    }
    LaunchedEffect(recording) {
        if (!recording) return@LaunchedEffect
        levels.clear()
        repeat(WAVE_BARS) { levels += 0f }
        val start = System.currentTimeMillis()
        while (recording) {
            levels.removeAt(0)
            levels += recorder.level()
            seconds = ((System.currentTimeMillis() - start) / 1000).toInt()
            if (System.currentTimeMillis() - start >= VoiceRecorder.MAX_MS) {
                stopAndSend()
                break
            }
            delay(WAVE_TICK_MS)
        }
    }
    DisposableEffect(Unit) { onDispose { recorder.stopQuietly() } }

    // ── 화면 ──
    val waiting = thinking || listening
    LaunchedEffect(messages.size, waiting) {
        val last = messages.size + (if (waiting) 1 else 0) - 1
        if (last >= 0) listState.animateScrollToItem(last)
    }

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        AppTitle()
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = listState, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(messages) { ChatRow(it, avatar, petName) }
            if (waiting) item { ThinkingRow(avatar, petName, if (listening) "듣고 이해하는 중" else "생각하는 중") }
        }
        micError?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (recording) {
                RecordingBar(levels, seconds, Modifier.weight(1f))
                // 정지: 빨간 동그라미 안 네모
                FilledIconButton(
                    onClick = ::stopAndSend,
                    colors = IconButtonDefaults.filledIconButtonColors(containerColor = MaterialTheme.colorScheme.error),
                ) { Icon(StopIcon, contentDescription = "정지") }
            } else {
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it.take(INPUT_MAX) },
                    placeholder = { Text("메시지 입력") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { send(input) }),
                    modifier = Modifier.weight(1f),
                )
                if (input.isBlank()) {
                    FilledTonalIconButton(
                        onClick = {
                            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                                startRecording()
                            } else {
                                askMic.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        },
                        enabled = !listening,
                    ) { Icon(MicIcon, contentDescription = "말하기") }
                } else {
                    FilledIconButton(onClick = { send(input) }) { Icon(PaperPlane, contentDescription = "보내기") }
                }
            }
        }
    }
}

/** 음파 막대 수 */
private const val WAVE_BARS = 28

/** 음파를 새로 그리는 간격 */
private const val WAVE_TICK_MS = 70L

/** 입력 글자 수 상한 */
private const val INPUT_MAX = 200
