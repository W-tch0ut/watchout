package com.watchout.mobile.ui

import com.watchout.mobile.car.CarUiState
import androidx.compose.foundation.layout.ColumnScope
import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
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
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarLinkState
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.safety.SafetyPhrase

/**
 * 로봇카 화면 (본인 모드).
 * 폰이 Wi-Fi로 로봇카를 찾아 직접 연결한다. 워치는 폰을 통해 제스처 명령을 보내고, 연결 상태만 본다.
 *
 * 로봇카가 연결돼 있지 않으면(OFF) 찾기·목록을 보여 준다. 평소에는 [CarRequiredScreen]이 앞을 막아서
 * 여기서 OFF를 보는 것은 ⚙️ 설정의 연결 화면이나 개발자 모드일 때다 (#139).
 *
 * @param manage true: ⚙️ 설정 안의 연결 화면 (끊기 버튼이 있다). false: 🚗 로봇카 탭 (#113)
 */
@Composable
fun CarScreen(vm: CarViewModel, manage: Boolean = true) {
    val state by vm.state.collectAsStateWithLifecycle()
    val connected = state.link.state != LinkState.OFF
    val dev by DevMode.on.collectAsStateWithLifecycle()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        AppTitle()
        // 끊기는 실수로 누르지 않게 문장을 따라 써야 한다 (#113, 보호자 삭제와 같은 안전장치)
        var confirmDisconnect by remember { mutableStateOf(false) }
        LinkCard(state.link, onDisconnect = if (manage) ({ confirmDisconnect = true }) else null, onRetry = vm::retry)
        if (confirmDisconnect) {
            TypedConfirmDialog(
                title = "로봇카 연결을 끊을까요?",
                message = "연결을 끊으면 손짓·채팅 명령과 넘어짐 확인이 로봇카로 가지 않아요.",
                phrase = SafetyPhrase.carDisconnect(state.link.car?.name ?: "로봇카"),
                confirmLabel = "끊기",
                onConfirm = {
                    confirmDisconnect = false
                    vm.disconnect()
                },
                onDismiss = { confirmDisconnect = false },
            )
        }

        if (connected) {
            CommandButtons(
                enabled = state.canCommand,
                message = state.commandMessage,
                onCall = vm::callCar,
                onStop = vm::stopCar,
            )
            if (dev) {
                // 개발자 모드에서만 보임 (#139, 제목 7번 누르기): 워치 없이 #78 흐름 확인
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
            Text("로봇카를 켜고 찾아서 연결해 주세요.", style = MaterialTheme.typography.bodyMedium)
            CarFinder(state, vm)
        }
    }
}

/**
 * **로봇카 연결하기** (#139). 로봇카가 연결되기 전에는 탭도 없이 이 화면만 보인다. 닫는 버튼이 없다.
 * WatchOut은 로봇카와 함께 쓰는 앱이라, 로봇카 없이는 부르기·채팅·손짓·넘어짐 확인이 모두 소용없어서다.
 * 언제 보이는지는 [CarGate]가 정한다. 개발자 모드(제목 7번 누르기)면 보이지 않는다 — 데모카로 시험할 때.
 *
 * 로봇카를 눌러 연결을 시작하면 "연결 중…"을 보여 주고, 처음 연결이 안 되면 [다시 시도]와 함께 이 화면에 남는다.
 * 아래 탭에는 이 화면(🚗)과 ⚙️ 설정만 있다. 설정은 원래 자리(맨 오른쪽)에서 들어갈 수 있다 (PatientMode, #139).
 */
@Composable
fun CarRequiredScreen(vm: CarViewModel) {
    val state by vm.state.collectAsStateWithLifecycle()
    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        AppTitle()
        Text("🚗 로봇카 연결하기", style = MaterialTheme.typography.headlineSmall)
        Text(
            "WatchOut은 로봇카와 함께 써요. 로봇카를 켜고, 폰과 같은 Wi-Fi에 있는지 확인한 뒤 찾아서 연결해 주세요. " +
                "연결해야 앱을 시작할 수 있어요.",
            style = MaterialTheme.typography.bodyMedium,
        )
        LinkCard(state.link, onDisconnect = null, onRetry = vm::retry)
        CarFinder(state, vm)
    }
}

/** [로봇카 찾기] 버튼과 찾은 로봇카 목록. 누르면 연결한다 */
@Composable
private fun ColumnScope.CarFinder(state: CarUiState, vm: CarViewModel) {
    // 연결 중 알림(앱을 닫아도 연결 유지)과 낙상 알림을 띄우려면 알림 권한이 필요하다 (안드로이드 13+)
    val notifyPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    Button(onClick = vm::scan, enabled = !state.scanning, modifier = Modifier.fillMaxWidth()) {
        if (state.scanning) CircularProgressIndicator(Modifier.padding(end = 8.dp), strokeWidth = 2.dp)
        Text(if (state.scanning) "찾는 중…" else "로봇카 찾기")
    }
    state.scanMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.weight(1f)) {
        items(state.cars, key = { it.key }) { car -> // id가 같은 차가 둘이어도 key가 겹치지 않게 (#126)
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

/**
 * 📣 이리 와 · ✋ 멈춰 (#124). 워치 제스처나 채팅 없이 바로 부르고 멈춘다 (데모 진행자, 워치를 안 쓰는 사용자).
 * 로봇카에 연결되지 않았으면 흐리게 두고 이유를 알려 준다.
 * 멈춰는 실수로 못 누르는 일이 없게 이리 와와 같은 크기로 나란히 둔다.
 */
@Composable
private fun CommandButtons(enabled: Boolean, message: String?, onCall: () -> Unit, onStop: () -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        Button(onClick = onCall, enabled = enabled, modifier = Modifier.weight(1f)) { Text("📣 이리 와") }
        Button(
            onClick = onStop,
            enabled = enabled,
            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
            modifier = Modifier.weight(1f),
        ) { Text("✋ 멈춰") }
    }
    when {
        !enabled -> Text("로봇카에 연결되면 눌러서 부르거나 멈출 수 있어요", style = MaterialTheme.typography.bodySmall)
        message != null -> Text(message, style = MaterialTheme.typography.bodySmall)
    }
}

/** 폰 ↔ 로봇카 연결 상태 */
@Composable
private fun LinkCard(link: CarLinkState, onDisconnect: (() -> Unit)?, onRetry: () -> Unit) {
    var help by remember { mutableStateOf(false) }
    if (help) ConnectHelpDialog(onDismiss = { help = false })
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
                // 연결이 안 될 때 (#138): 로봇카가 켜졌는지·같은 Wi-Fi인지 확인하고 바로 다시 시도할 수 있게
                if (link.state == LinkState.ERROR) {
                    Text("로봇카가 켜져 있고 폰과 같은 Wi-Fi인지 확인해 주세요", style = MaterialTheme.typography.bodySmall)
                    OutlinedButton(onClick = onRetry) { Text("다시 시도") }
                }
            }
            if (link.state != LinkState.OFF && onDisconnect != null) TextButton(onClick = onDisconnect) { Text("끊기") }
            // 연결이 안 됐을 때 맨 오른쪽 ? → 어디서 연결하는지 안내 (#139)
            if (link.state != LinkState.CONNECTED) {
                OutlinedButton(
                    onClick = { help = true },
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                    modifier = Modifier.size(36.dp),
                ) { Text("?", style = MaterialTheme.typography.titleMedium) }
            }
        }
    }
}

/** 연결 상자의 ? 를 누르면 뜨는 안내 (#139). 예전에는 화면에 늘 적혀 있던 문장 */
@Composable
private fun ConnectHelpDialog(onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("로봇카 연결") },
        text = {
            Text(
                "로봇카를 켜고 [로봇카 찾기]를 눌러, 목록에서 로봇카를 누르면 연결돼요. " +
                    "로봇카와 폰이 같은 Wi-Fi에 있어야 찾을 수 있어요.\n\n" +
                    "연결한 뒤 끊거나 다른 로봇카로 바꾸는 것은 ⚙️ 설정 → 🚗 로봇카에서 해요.",
            )
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("확인") } },
    )
}
