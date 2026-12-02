package com.watchout.mobile.ui

import android.Manifest
import android.content.pm.ApplicationInfo
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.AlertDialog
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.gesture.LinkState
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.car.CarLinkState
import com.watchout.mobile.car.CarViewModel

/**
 * 로봇카 화면 (본인 모드).
 * 폰이 Wi-Fi로 로봇카를 찾아 직접 연결한다. 워치는 폰을 통해 제스처 명령을 보내고, 연결 상태만 본다.
 *
 * @param manage true: ⚙️ 설정 안의 연결 화면 (찾기·연결·끊기). false: 🚗 로봇카 탭 (상태와 최근 기록만, #113)
 */
@Composable
fun CarScreen(vm: CarViewModel, user: AppUser, onChangeMode: () -> Unit, onSignOut: () -> Unit, manage: Boolean = true) {
    val state by vm.state.collectAsStateWithLifecycle()
    // 연결 중 알림(앱을 닫아도 연결 유지)과 낙상 알림을 띄우려면 알림 권한이 필요하다 (안드로이드 13+)
    val notifyPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LifecycleResumeEffect(Unit) {
        vm.checkWatch()
        onPauseOrDispose { }
    }
    val connected = state.link.state != LinkState.OFF

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ModeHeader(title = "로봇카", user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
        // 끊기는 실수로 누르지 않게 문장을 따라 써야 한다 (#113, 보호자 삭제와 같은 안전장치)
        var confirmDisconnect by remember { mutableStateOf(false) }
        LinkCard(state.link, onDisconnect = if (manage) ({ confirmDisconnect = true }) else null)
        if (confirmDisconnect) {
            val carName = state.link.car?.name ?: "로봇카"
            val phrase = "로봇카와의 연결을 끊습니다. ($carName)"
            var typed by remember { mutableStateOf("") }
            AlertDialog(
                onDismissRequest = { confirmDisconnect = false },
                title = { Text("로봇카 연결을 끊을까요?") },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("연결을 끊으면 손짓·채팅 명령과 넘어짐 확인이 로봇카로 가지 않아요.\n계속하려면 아래 문장을 똑같이 적어 주세요.")
                        Text(phrase, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.error)
                        OutlinedTextField(value = typed, onValueChange = { typed = it }, label = { Text("여기에 똑같이 적기") })
                    }
                },
                confirmButton = {
                    TextButton(
                        enabled = typed.trim().replace(Regex("\\s+"), " ") == phrase,
                        onClick = {
                            confirmDisconnect = false
                            vm.disconnect()
                        },
                    ) { Text("끊기", color = MaterialTheme.colorScheme.error) }
                },
                dismissButton = { TextButton(onClick = { confirmDisconnect = false }) { Text("취소") } },
            )
        }

        if (connected || !manage) {
            if (!connected) {
                Text("로봇카 연결은 ⚙️ 설정 → 🚗 로봇카에서 해요.", style = MaterialTheme.typography.bodyMedium)
            }
            if (isDebuggable()) {
                // 개발용(debug 빌드에서만 보임): 워치 없이 #78 흐름 확인. 실제 사용자 화면에는 나오지 않는다
                OutlinedButton(onClick = vm::testFall, modifier = Modifier.fillMaxWidth()) {
                    Text("🆘 낙상 테스트 (개발용 · 워치 없이)")
                }
                state.testFallMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            }
            Text("최근 일", style = MaterialTheme.typography.titleSmall)
            LazyColumn(verticalArrangement = Arrangement.spacedBy(2.dp), modifier = Modifier.weight(1f)) {
                if (state.events.isEmpty()) item { Text("워치로 손짓하면 여기에 기록돼요", style = MaterialTheme.typography.bodySmall) }
                items(state.events) { Text(it, style = MaterialTheme.typography.bodySmall) }
            }
        } else {
            Button(onClick = vm::scan, enabled = !state.scanning, modifier = Modifier.fillMaxWidth()) {
                if (state.scanning) CircularProgressIndicator(Modifier.padding(end = 8.dp), strokeWidth = 2.dp)
                Text(if (state.scanning) "찾는 중…" else "로봇카 찾기")
            }
            state.scanMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.weight(1f)) {
                items(state.cars, key = { it.id }) { car ->
                    Card(
                        onClick = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                notifyPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
                            }
                            vm.connect(car)
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(Modifier.padding(16.dp)) {
                            Text(car.name, style = MaterialTheme.typography.titleMedium)
                            Text("${car.host}:${car.port} · 눌러서 연결", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        }
    }
}

/** 폰 ↔ 로봇카 연결 상태 */
@Composable
private fun LinkCard(link: CarLinkState, onDisconnect: (() -> Unit)?) {
    Card(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    when (link.state) {
                        LinkState.OFF -> "🚗 연결 안 됨"
                        LinkState.CONNECTING -> "🚗 ${link.car?.name} 연결 중…"
                        LinkState.CONNECTED -> "🚗 ${link.car?.name} 연결됨 ✓"
                        LinkState.ERROR -> "🚗 ${link.car?.name} 연결 끊김 (다시 연결 중)"
                    },
                    style = MaterialTheme.typography.titleMedium,
                )
                if (link.message.isNotEmpty() && link.state != LinkState.OFF) {
                    Text(link.message, style = MaterialTheme.typography.bodyMedium)
                }
            }
            if (link.state != LinkState.OFF && onDisconnect != null) TextButton(onClick = onDisconnect) { Text("끊기") }
        }
    }
}

/** debug 빌드(개발자가 PC에서 설치한 앱)인가. 개발용 버튼은 이때만 보인다 */
@Composable
private fun isDebuggable(): Boolean =
    LocalContext.current.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
