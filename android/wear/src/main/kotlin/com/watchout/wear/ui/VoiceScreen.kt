// 음성 명령 화면 (#69): 가운데 동그란 버튼을 누르면 삼성 음성 입력 창이 열리고(#325), 없으면 누르고 있는 동안만 듣는다.
// 상태와 동작은 voice/VoiceViewModel에 있다.
package com.watchout.wear.ui

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import com.watchout.wear.voice.SamsungVoiceInput
import com.watchout.wear.voice.VoiceUiState
import com.watchout.wear.voice.VoiceViewModel

/**
 * 음성 명령 화면 (#69).
 *
 * 삼성 음성 입력이 있으면(#325) 버튼을 누를 때 삼성 입력 창이 열리고, 말이 끝나면 들은 말을 해석해 명령을 보낸다
 * (펫 채팅 #113과 같은 입력 창). 없으면 버튼을 **누르고 있는 동안만** 기기 안 인식으로 듣는다(무전기처럼).
 * 어느 쪽이든 버튼을 누를 때만 들으므로 TV 소리에 잘못 반응하지 않는다.
 */
@Composable
fun VoiceScreen(vm: VoiceViewModel) {
    val context = LocalContext.current
    var micGranted by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED,
        )
    }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { micGranted = it }
    // 삼성 음성 입력 창 (#325). 취소하면 빈 목록
    val samsungInput = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        vm.onSamsungResult(if (r.resultCode == Activity.RESULT_OK) SamsungVoiceInput.candidates(r.data) else emptyList())
    }

    KeepScreenOn()
    DisposableEffect(Unit) { onDispose { vm.leave() } }

    val state = vm.state
    Scaffold(timeText = { TimeText() }) {
        Column(
            modifier = Modifier.fillMaxSize().padding(horizontal = 20.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            if (state is VoiceUiState.Unavailable) {
                Text(
                    "이 워치에는 쓸 수 있는 음성 인식이 없어요.\n(삼성 키보드 음성 입력이 필요해요)",
                    style = MaterialTheme.typography.caption2,
                    color = WarnPink,
                    textAlign = TextAlign.Center,
                )
                return@Column
            }

            Text(
                text = (if (vm.useSamsung) samsungHint(state) else null) ?: statusText(state, micGranted || vm.useSamsung),
                style = MaterialTheme.typography.caption2,
                color = Color.Gray,
                textAlign = TextAlign.Center,
                maxLines = 3,
            )
            TalkButton(
                listening = state is VoiceUiState.Listening,
                onPress = {
                    if (vm.useSamsung) {
                        // 삼성 입력 창이 듣고 결과를 돌려준다. 손을 떼기를 기다리지 않는다
                        if (vm.openSamsung()) {
                            runCatching { samsungInput.launch(SamsungVoiceInput.intent("로봇카에게 말하기")) }
                                .onFailure { vm.onSamsungResult(emptyList()) }
                        }
                        false
                    } else if (micGranted) {
                        vm.startListening()
                        true
                    } else {
                        askMic.launch(Manifest.permission.RECORD_AUDIO)
                        false
                    }
                },
                onRelease = vm::finishListening,
            )
            Text(
                text = vm.lastCommandJson ?: "보낸 명령 없음",
                style = MaterialTheme.typography.caption3,
                color = if (vm.lastCommandJson != null) Blue else Color.Gray,
                textAlign = TextAlign.Center,
            )
        }
    }
}

// ── 내부 도움 함수 ──

private fun statusText(state: VoiceUiState, micGranted: Boolean): String = when {
    !micGranted -> "버튼을 눌러 마이크를 허용해 주세요"
    state is VoiceUiState.Listening -> state.heard.ifEmpty { "듣는 중…" }
    state is VoiceUiState.SamsungOpen -> "듣는 중…"
    state is VoiceUiState.Idle && state.hint != null -> state.hint
    else -> "누른 채로 말하세요\n\"이리 와\" \"멈춰\""
}

/** 삼성 음성 입력을 쓸 때의 기본 안내 (누르고 있을 필요 없음) */
private fun samsungHint(state: VoiceUiState): String? =
    if (state is VoiceUiState.Idle && state.hint == null) "눌러서 말하세요\n\"이리 와\" \"멈춰\"" else null

/**
 * 누르는 동안만 듣는 동그란 버튼.
 * 일반 Button은 "눌렀다 뗀 뒤" 한 번만 알려 주므로, 누름·뗌을 따로 알 수 있게 직접 만든다.
 *
 * @param onPress 눌렀을 때. 듣기를 시작했으면 true (권한이 없어서 묻기만 했으면 false)
 */
@Composable
private fun TalkButton(listening: Boolean, onPress: () -> Boolean, onRelease: () -> Unit) {
    // pointerInput 블록은 한 번만 만들어지므로, 매번 바뀌는 콜백은 최신 값을 따로 들고 있는다.
    val press by rememberUpdatedState(onPress)
    val release by rememberUpdatedState(onRelease)
    Box(
        modifier = Modifier
            .padding(vertical = 8.dp)
            .size(76.dp)
            .clip(CircleShape)
            .background(if (listening) Red else Blue)
            .pointerInput(Unit) {
                detectTapGestures(
                    onPress = {
                        if (press()) {
                            // 손을 뗄 때까지(또는 손가락이 밖으로 미끄러질 때까지) 기다린다
                            tryAwaitRelease()
                            release()
                        }
                    },
                )
            },
        contentAlignment = Alignment.Center,
    ) {
        Text(if (listening) "듣는 중" else "🎤", fontSize = if (listening) 14.sp else 28.sp, color = Color.Black)
    }
}
