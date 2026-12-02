package com.watchout.wear.ui

import android.Manifest
import android.app.Activity
import android.app.RemoteInput
import android.content.Intent
import android.content.pm.PackageManager
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.watchout.gesture.WatchLink
import com.watchout.wear.demo.ChatLine
import com.watchout.wear.demo.DemoState
import com.watchout.wear.demo.PhoneLink
import com.watchout.wear.demo.VoicePhase
import com.watchout.wear.voice.VoiceRecorder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlinx.coroutines.delay

private const val MAX_CHARS = 200
private val PetColor = Color(0xFF8AB4F8)
private val RecColor = Color(0xFFFF5252)

/**
 * 💬 펫 채팅 (#113). 워치 메시지 앱처럼: 대화가 위로 쌓이고(맨 아래가 최신), 대화 끝에 종이비행기 버튼.
 *
 * 종이비행기를 누르면 **삼성 음성 입력기**가 바로 열린다 (삼성 키보드가 음성 입력 요청을 받는다).
 * 말하고 확인하면 그 글자를 폰으로 보낸다. 손가락 맞대기(유니버설 제스처)로도 누를 수 있다.
 * 삼성 음성 입력기가 없는 워치에서는 앱이 직접 녹음해 폰(서버 음성 인식)으로 받아쓴다.
 */
@Composable
fun ChatScreen() {
    val context = LocalContext.current
    val recorder = remember { VoiceRecorder(context) }
    val phase = DemoState.voicePhase

    fun sendText(text: String) {
        DemoState.chatPending = text
        DemoState.voiceDraft = null
        DemoState.voicePhase = VoicePhase.IDLE
        PhoneLink.sendToPhone(context, WatchLink.MSG_CHAT, text.take(MAX_CHARS))
    }

    // 1) 삼성 음성 입력기 (있으면 이것만 쓴다)
    val samsungVoice = remember {
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .setPackage(SAMSUNG_KEYBOARD)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR")
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "멍멍이에게 말하기")
    }
    val hasSamsungVoice = remember { samsungVoice.resolveActivity(context.packageManager) != null }
    val voiceInput = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode != Activity.RESULT_OK) return@rememberLauncherForActivityResult
        val data = r.data ?: return@rememberLauncherForActivityResult
        // 음성 입력 결과(EXTRA_RESULTS) 또는 키보드 입력 결과(RemoteInput) 둘 다 받는다
        val text = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
            ?: RemoteInput.getResultsFromIntent(data)?.let { b -> b.keySet().firstNotNullOfOrNull { b.getCharSequence(it)?.toString() } }
        text?.trim()?.takeIf { it.isNotEmpty() }?.let(::sendText)
    }

    // 2) 없으면: 앱이 직접 녹음 → 폰이 받아쓰기 → 확인 → 보내기
    fun startRecording() {
        DemoState.voiceDraft = null
        DemoState.voicePhase = if (recorder.start()) VoicePhase.RECORDING else VoicePhase.IDLE
    }
    fun stopAndTranscribe() {
        val audio = recorder.stop()
        if (audio == null) {
            DemoState.voicePhase = VoicePhase.IDLE
        } else {
            DemoState.voicePhase = VoicePhase.TRANSCRIBING
            PhoneLink.sendBytesToPhone(context, WatchLink.MSG_VOICE_PREVIEW, audio)
        }
    }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) startRecording()
    }

    val onPlane: () -> Unit = {
        when (phase) {
            VoicePhase.IDLE -> when {
                hasSamsungVoice -> voiceInput.launch(samsungVoice)
                ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED ->
                    startRecording()
                else -> askMic.launch(Manifest.permission.RECORD_AUDIO)
            }
            VoicePhase.RECORDING -> stopAndTranscribe()
            VoicePhase.TRANSCRIBING -> Unit
            VoicePhase.CONFIRM -> DemoState.voiceDraft?.let(::sendText) ?: Unit
        }
    }

    LaunchedEffect(phase) {
        when (phase) {
            VoicePhase.RECORDING -> {
                delay(VoiceRecorder.MAX_MS.toLong())
                if (DemoState.voicePhase == VoicePhase.RECORDING) stopAndTranscribe()
            }
            VoicePhase.TRANSCRIBING -> {
                delay(TRANSCRIBE_TIMEOUT_MS)
                if (DemoState.voicePhase == VoicePhase.TRANSCRIBING) DemoState.voicePhase = VoicePhase.IDLE
            }
            else -> Unit
        }
    }
    DisposableEffect(Unit) {
        onDispose {
            recorder.stopQuietly()
            if (DemoState.voicePhase == VoicePhase.RECORDING) DemoState.voicePhase = VoicePhase.IDLE
        }
    }

    // 대화: 오래된 것이 위, 최신이 아래. 맨 끝에 종이비행기 버튼 (그 아래로 빈 공간 없이)
    val lines = DemoState.chat
    // 보내는 중인 말의 시각: 다시 그릴 때마다 바뀌지 않게 보낸 말이 바뀔 때만 잰다
    val pendingAt = remember(DemoState.chatPending) { System.currentTimeMillis() }
    val listState = rememberScalingLazyListState()
    val extra = (if (DemoState.chatPending != null) 2 else 0) + (if (DemoState.voiceDraft != null) 1 else 0)
    val lastIndex = (if (lines.isEmpty() && DemoState.chatPending == null) 1 else lines.size) + extra
    LaunchedEffect(lastIndex) { listState.scrollToItem(lastIndex) }

    ScalingLazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize(),
        horizontalAlignment = Alignment.CenterHorizontally,
        autoCentering = null,
        contentPadding = PaddingValues(top = 28.dp, bottom = 4.dp),
    ) {
        if (lines.isEmpty() && DemoState.chatPending == null) {
            item {
                Text(
                    "종이비행기를 누르고 말해 보세요\n'이리 와', '휴대폰 가져다줘' 🐶",
                    style = MaterialTheme.typography.caption2,
                    textAlign = TextAlign.Center,
                    color = Color.Gray,
                )
            }
        }
        items(lines) { ChatBubble(it) }
        DemoState.chatPending?.let {
            item { ChatBubble(ChatLine(true, it, null, true, pendingAt)) }
            item { ThinkingBubble() } // 폰·서버가 답하는 동안
        }
        DemoState.voiceDraft?.let { item { ChatBubble(ChatLine(true, it, null, true), note = "종이비행기를 누르면 보내요") } }
        item {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                when (phase) {
                    VoicePhase.RECORDING -> Text("🔴 듣는 중… 다 말하면 누르세요", style = MaterialTheme.typography.caption3, color = RecColor)
                    VoicePhase.TRANSCRIBING -> Text("👂 받아쓰는 중…", style = MaterialTheme.typography.caption3, color = Color.LightGray)
                    else -> Unit
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (phase == VoicePhase.CONFIRM) {
                        Button(
                            onClick = {
                                DemoState.voiceDraft = null
                                DemoState.voicePhase = VoicePhase.IDLE
                            },
                            colors = ButtonDefaults.secondaryButtonColors(),
                            modifier = Modifier.size(ButtonDefaults.SmallButtonSize),
                        ) { Text("✕") }
                    }
                    Button(
                        onClick = onPlane,
                        enabled = phase != VoicePhase.TRANSCRIBING,
                        colors = if (phase == VoicePhase.RECORDING) {
                            ButtonDefaults.buttonColors(backgroundColor = RecColor)
                        } else {
                            ButtonDefaults.primaryButtonColors()
                        },
                        modifier = Modifier.size(ButtonDefaults.DefaultButtonSize),
                    ) {
                        if (phase == VoicePhase.RECORDING) {
                            Text("⏹")
                        } else {
                            Icon(PaperPlane, contentDescription = "보내기", modifier = Modifier.size(24.dp))
                        }
                    }
                }
            }
        }
    }
}

private const val TRANSCRIBE_TIMEOUT_MS = 15_000L
private const val SAMSUNG_KEYBOARD = "com.samsung.android.honeyboard"

private val TIME = SimpleDateFormat("a h:mm", Locale.KOREA)

@Composable
private fun ChatBubble(line: ChatLine, note: String? = null) {
    val time = if (line.timeMs > 0) TIME.format(Date(line.timeMs)) else ""
    if (line.user) {
        Column(Modifier.fillMaxWidth(0.92f).padding(vertical = 2.dp), horizontalAlignment = Alignment.End) {
            if (line.fromWatch) Text("워치에서 보냄", style = MaterialTheme.typography.caption3, color = Color.Gray)
            Row(verticalAlignment = Alignment.Bottom) {
                if (time.isNotEmpty()) Text(time, style = MaterialTheme.typography.caption3, color = Color.Gray, modifier = Modifier.padding(end = 3.dp))
                Text(line.text, color = Color.White, style = MaterialTheme.typography.body2, textAlign = TextAlign.End)
            }
            note?.let { Text(it, style = MaterialTheme.typography.caption3, color = Color.Gray) }
        }
    } else {
        Row(Modifier.fillMaxWidth(0.92f).padding(vertical = 2.dp), verticalAlignment = Alignment.Top) {
            PetFace(DemoState.petAvatar)
            Column(Modifier.padding(start = 4.dp)) {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(line.text, color = PetColor, style = MaterialTheme.typography.body2)
                    if (time.isNotEmpty()) Text(time, style = MaterialTheme.typography.caption3, color = Color.Gray, modifier = Modifier.padding(start = 3.dp))
                }
                line.command?.let { Text("로봇카: $it", style = MaterialTheme.typography.caption3, color = Color.Gray) }
                note?.let { Text(it, style = MaterialTheme.typography.caption3, color = Color.Gray) }
            }
        }
    }
}

/** 로봇카 프로필 사진 (작게). 폰 설정에서 정하지 않았으면 기본 동그라미 */
@Composable
private fun PetFace(image: ImageBitmap?) {
    val m = Modifier.size(20.dp).clip(CircleShape)
    if (image != null) {
        Image(image, contentDescription = "멍멍이", contentScale = ContentScale.Crop, modifier = m)
    } else {
        Box(m.background(Color(0xFF3A4A6B)), contentAlignment = Alignment.Center) {
            Icon(PawIcon, contentDescription = null, tint = PetColor, modifier = Modifier.size(12.dp))
        }
    }
}

/** 펫이 답을 생각하는 동안 (점 세 개가 깜빡인다) */
@Composable
private fun ThinkingBubble() {
    val t = rememberInfiniteTransition(label = "thinking")
    val phase by t.animateFloat(0f, 3f, infiniteRepeatable(tween(900), RepeatMode.Restart), label = "dots")
    ChatBubble(ChatLine(false, "생각하는 중" + ".".repeat(phase.toInt() + 1), null, false))
}

/**
 * 짝인 폰이 **보호자 모드**일 때의 워치 첫 화면 (#113).
 * 보호자 워치는 넘어짐 감지·제스처를 하지 않는다. 가족 응급 알림은 폰 푸시 알림이 워치로 그대로 온다.
 */
@Composable
fun GuardianWatchScreen(onTitleTap: () -> Unit) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        DevTitle(onTitleTap = onTitleTap, small = true)
        Text("👪 보호자 모드", style = MaterialTheme.typography.title3)
        Text(
            "가족이 넘어지면 폰 알림이\n이 워치로 와요.\n\n넘어짐 감지·제스처는\n본인(환자) 워치에서만 해요.",
            style = MaterialTheme.typography.caption2,
            textAlign = TextAlign.Center,
            color = Color.LightGray,
            modifier = Modifier.padding(top = 6.dp),
        )
    }
}
