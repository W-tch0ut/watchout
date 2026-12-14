// 🚗 로봇카 화면들 (#113·#124·#138·#139·#153·#189).
// CarScreen(연결 상자·명령 버튼·🕹 조이스틱(#205)·개발용 시험·최근 일), CarRequiredScreen(처음 연결하기), 찾기 목록·연결 상자·도움말.
package com.watchout.mobile.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.gesture.CarButton
import com.watchout.gesture.CarButtons
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarLinkState
import com.watchout.mobile.car.CarUiState
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.car.PhoneBeacon
import com.watchout.mobile.car.StopNotice
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.safety.SafetyPhrase

// ── 화면 ──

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
        // 개발자 모드에서는 문장 따라 쓰기 없이 바로 끊는다 (#155): 시험하면서 차를 자주 바꿔 연결하기 때문
        val onDisconnect: () -> Unit = {
            if (dev) {
                vm.disconnect()
            } else {
                confirmDisconnect = true
            }
        }
        LinkCard(state.link, onDisconnect = if (manage) onDisconnect else null, onRetry = vm::retry)
        CarLoginDialogHost(state, vm) // 차에 비밀번호가 걸려 있으면 (#189)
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
        if (dev) {
            // 개발자 모드에서만 (#153): 로봇카에 명령 없이 폰 화면만 깜빡인다. 로봇카 빛 찾기 시험용.
            // 시간으로 꺼지지 않고, 누르거나 로봇카가 다가오면 꺼진다 (#157)
            // 연결 안 돼 있어도 쓸 수 있게 연결 상자 바로 아래에 둔다 (워치 개발자 모드 "빛 신호 테스트"와 같음)
            OutlinedButton(onClick = { PhoneBeacon.shared.startTest() }, modifier = Modifier.fillMaxWidth()) {
                Text("💡 빛 신호 테스트 (로봇카에 명령 안 보냄)")
            }
        }

        if (connected) {
            // 버튼·🎮 다른 명령·최근 일을 **한 목록**에 넣어 화면 전체가 같이 스크롤된다.
            // (예전처럼 고정 Column 아래에 "최근 일" 목록만 weight(1f)로 두면, 다른 명령을 펼쳤을 때
            //  그 목록이 0 높이로 눌리고 넘친 버튼은 화면 밖으로 잘려 스크롤할 수 없었다)
            // 조종 중에는 목록 위에 반투명 조종 층(DriveOverlay)이 겹친다. 아래 🛑 강제 정지는 이 상자 밖이라 늘 누를 수 있다
            Box(Modifier.weight(1f)) {
                LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    state.stopNotice?.let { notice ->
                        // 로봇카가 하던 일을 멈춘 까닭 + 🔁 다시 하기 (#269). 저절로 다시 가지 않고 사람이 눌러야 한다
                        item { StopNoticeCard(notice, onRetry = vm::retryStopped, onDismiss = vm::dismissStopNotice) }
                    }
                    item {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            CommandButtons(
                                enabled = state.canCommand,
                                message = state.commandMessage,
                                onCall = vm::callCar,
                                onStop = vm::stopCar,
                            )
                        }
                    }
                    item {
                        // 🔊/🔇 로봇카 소리 안내 켜기·끄기 (끄면 펫 소리를 전혀 내지 않는다)
                        OutlinedButton(onClick = vm::toggleSpeaker, modifier = Modifier.fillMaxWidth()) {
                            Text(if (state.speakerOn) "🔊 로봇카 소리 켜짐 (누르면 끔)" else "🔇 로봇카 소리 꺼짐 (누르면 켬)")
                        }
                    }
                    item {
                        // 🕹 조이스틱 조종 (#205): 평소엔 잠겨 있고, 조종 시작을 누를 때만 화면 위에 조이스틱이 나온다
                        DrivePad(drive = state.drive, connected = state.canCommand, onStart = vm::startDriving)
                    }
                    item {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            MoreCommands(enabled = state.canCommand, onPress = vm::press)
                        }
                    }
                    if (dev) {
                        // 개발자 모드에서만 보임 (#139, 제목 7번 누르기): 워치 없이 #78 흐름 확인
                        item {
                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                OutlinedButton(onClick = vm::testFall, modifier = Modifier.fillMaxWidth()) {
                                    Text("🆘 낙상 테스트 (개발용 · 워치 없이)")
                                }
                                state.testFallMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                                // 갤럭시 낙상 알림 흉내 (#141): 진짜로 넘어지지 않고 삼성 알림 뒤 흐름을 시험 (30초 대신 5초, 삼성 SOS 안 나감)
                                OutlinedButton(onClick = { vm.simulateSamsungFall(answerOk = false) }, modifier = Modifier.fillMaxWidth()) {
                                    Text("⌚ 갤럭시 낙상 알림 흉내 (응답 없음)")
                                }
                                OutlinedButton(onClick = { vm.simulateSamsungFall(answerOk = true) }, modifier = Modifier.fillMaxWidth()) {
                                    Text("⌚ 갤럭시 낙상 알림 흉내 (괜찮아요)")
                                }
                                state.samsungSimMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                            }
                        }
                    }
                    item { Text("최근 일", style = MaterialTheme.typography.titleSmall) }
                    if (state.events.isEmpty()) item { Text("워치로 손짓하면 여기에 기록돼요", style = MaterialTheme.typography.bodySmall) }
                    items(state.events) { Text(it, style = MaterialTheme.typography.bodySmall) }
                }
                if (state.drive.unlocked) { // 나타날 때 통통 튀는 것은 DriveOverlay가 한다
                    DriveOverlay(
                        drive = state.drive,
                        onEnd = { vm.endDriving() },
                        onInput = vm::setDriveInput,
                        modifier = Modifier.fillMaxSize(),
                    )
                }
            }
            // 목록을 아래로 내려 봤어도 🛑 강제 정지는 늘 화면 맨 아래에 있다 (멈춤 명령이 가장 먼저, CLAUDE.md).
            // 보통 멈춤(✋ 멈춰)은 맨 위 📣 이리 와 옆에 있어서 여기에는 두지 않는다 (2026-12-10 사용자 결정).
            // 강제 정지: 무엇을 하든(집 가기·가져오기·팔) 멈추고, 사람이 다시 시킬 때까지 스스로 움직이지 않는다.
            // 연결이 이상해 보여도 눌러 볼 수 있게 늘 켜 둔다
            Button(
                onClick = vm::emergencyStop,
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF8B0000)),
                modifier = Modifier.fillMaxWidth(),
            ) { Text("🛑 강제 정지") }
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
        CarLoginDialogHost(state, vm) // 처음 연결하는 차에 비밀번호가 걸려 있으면 (#189)
        CarFinder(state, vm)
    }
}

// ── 화면 조각 ──

/**
 * 로봇카가 멈춘 까닭 카드 (#269): "⏸ 멈췄어요 · 장애물" + 차가 보낸 문구.
 * 차가 다시 할 수 있다고 했을 때만 [🔁 다시 하기]가 보인다(차가 정함). [닫기]는 카드만 닫는다.
 */
@Composable
private fun StopNoticeCard(notice: StopNotice, onRetry: () -> Unit, onDismiss: () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(notice.title, style = MaterialTheme.typography.titleMedium)
            if (notice.message.isNotBlank()) Text(notice.message, style = MaterialTheme.typography.bodyMedium)
            Text(
                if (notice.retryable) "1분 안에만 다시 할 수 있어요" else "지금은 다시 할 수 없어요",
                style = MaterialTheme.typography.bodySmall,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                if (notice.retryable) {
                    Button(onClick = onRetry, modifier = Modifier.weight(1f)) { Text("🔁 다시 하기") }
                }
                TextButton(onClick = onDismiss) { Text("닫기") }
            }
        }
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
        Button(onClick = onCall, enabled = enabled, modifier = Modifier.weight(1f)) { Text(CarButtons.CALL.title) }
        Button(
            onClick = onStop,
            enabled = enabled,
            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
            modifier = Modifier.weight(1f),
        ) { Text(CarButtons.STOP.title) }
    }
    when {
        !enabled -> Text("로봇카에 연결되면 눌러서 부르거나 멈출 수 있어요", style = MaterialTheme.typography.bodySmall)
        message != null -> Text(message, style = MaterialTheme.typography.bodySmall)
    }
}

/**
 * 🎮 다른 명령: [CarButtons.PHONE_GROUPS]의 버튼 (함께하기·가져오기). 움직이기는 위 🕹 조이스틱이 맡는다 (#205).
 * 평소엔 접어 둬서 "최근 일" 칸을 가리지 않는다. 펼친 상태는 화면을 돌려도 남는다.
 * 한 줄에 [PER_ROW]개씩 같은 너비로 둔다 (마지막 줄이 모자라면 빈칸으로 채워 너비를 맞춘다).
 * 멈춰는 여기에 없고 늘 위에 크게 있다.
 */
@Composable
private fun MoreCommands(enabled: Boolean, onPress: (CarButton) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    OutlinedButton(onClick = { open = !open }, modifier = Modifier.fillMaxWidth()) {
        Text(if (open) "🎮 다른 명령 접기 ▲" else "🎮 다른 명령 ▼")
    }
    if (!open) return
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        CarButtons.PHONE_GROUPS.forEach { group ->
            Text(group.title, style = MaterialTheme.typography.labelMedium)
            group.buttons.chunked(PER_ROW).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                    row.forEach { b ->
                        OutlinedButton(
                            onClick = { onPress(b) },
                            enabled = enabled,
                            contentPadding = PaddingValues(horizontal = 4.dp, vertical = 8.dp),
                            modifier = Modifier.weight(1f),
                        ) { Text(b.title, maxLines = 2, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall) }
                    }
                    repeat(PER_ROW - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

/** 🎮 다른 명령 한 줄에 놓는 버튼 수. 버튼 글자는 6자 이하(CarButtonsTest)라 폰 세로 화면 3칸에 들어간다 */
private const val PER_ROW = 3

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
