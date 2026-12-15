// 🚗 로봇카 화면들 (#113·#124·#138·#139·#153·#189).
// CarScreen(연결 상자·최근 일(스크롤)·다른 명령 2줄·이리 와/멈춰·🕹 조이스틱(#205)·🛠 개발용 창), CarRequiredScreen(처음 연결하기), 찾기 목록·연결 상자·도움말.
package com.watchout.mobile.ui

import android.Manifest
import android.os.Build
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.gesture.CarButton
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.LinkState
import com.watchout.mobile.car.CarLinkState
import com.watchout.mobile.car.CarUiState
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.car.PhoneBeacon
import com.watchout.mobile.car.StopNotice
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.safety.SafetyPhrase
import kotlin.math.roundToInt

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
        var speakerDialog by remember { mutableStateOf(false) }
        // 개발자 모드에서는 문장 따라 쓰기 없이 바로 끊는다 (#155): 시험하면서 차를 자주 바꿔 연결하기 때문
        val onDisconnect: () -> Unit = {
            if (dev) {
                vm.disconnect()
            } else {
                confirmDisconnect = true
            }
        }
        // 연결됐으면 오른쪽에 🔊/🔇 (로봇카 소리 안내 켜기·끄기, 끄면 펫 소리를 전혀 내지 않는다)
        LinkCard(
            state.link,
            onDisconnect = if (manage) onDisconnect else null,
            onRetry = vm::retry,
            speakerOn = state.speakerOn,
            speakerVolume = state.speakerVolume,
            onOpenSpeaker = { speakerDialog = true },
        )
        if (speakerDialog) {
            SpeakerDialog(
                on = state.speakerOn,
                volume = state.speakerVolume,
                onSetOn = vm::setSpeakerOn,
                onSetVolume = vm::setSpeakerVolume,
                onDismiss = { speakerDialog = false },
            )
        }
        CarLoginDialogHost(state, vm) // 차에 비밀번호가 걸려 있으면 (#189)
        CommandProblemToast(state.commandSeq, state.commandMessage)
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
            var devTools by rememberSaveable { mutableStateOf(false) }
            // 연결 카드 바로 밑에 "최근 일"이 남은 칸을 채우고 **그 칸 안에서만** 스크롤한다 (2026-12-11 사용자 결정, #254).
            // 그 아래(엄지가 닿는 쪽)에 다른 명령 2줄 → 이리 와·멈춰 → 조종 시작. 기록이 쌓여도 버튼 자리는 그대로다.
            // 조종 중에는 버튼 자리만 조종 층(DriveOverlay: 조이스틱·돌기·조종 끝)으로 바뀌고 기록은 크기 그대로 보인다.
            // 실수로 다른 명령이 가지 않게 다른 버튼은 숨긴다. 🛑 강제 정지는 그 아래에 늘 있다
            Box(Modifier.weight(1f)) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    state.stopNotice?.let { notice ->
                        // 로봇카가 하던 일을 멈춘 까닭 + 🔁 다시 하기 (#269). 저절로 다시 가지 않고 사람이 눌러야 한다.
                        // 기록 칸 맨 위에 둔다: 버튼 칸 자리는 그대로라 엄지 위치가 바뀌지 않는다
                        StopNoticeCard(notice, onRetry = vm::retryStopped, onDismiss = vm::dismissStopNotice)
                    }
                    RecentEvents(events = state.events, dev = dev, onDevTools = { devTools = true }, modifier = Modifier.weight(1f).fillMaxWidth())
                }
                // 조종 중 앞이 막히면 빨간 알림을 기록 칸 아래쪽에 겹쳐 띄운다 (조종 칸을 가리지 않게)
                if (state.drive.unlocked && state.drive.blocked) {
                    BlockedBanner(Modifier.align(Alignment.BottomCenter).padding(8.dp))
                }
            }
            if (devTools) DevToolsDialog(state, vm, onDismiss = { devTools = false })
            // 버튼 칸. 조종 중에는 같은 높이 그대로 조종 층이 덮는다: 밑의 버튼은 자리만 지키고(투명) 눌리지 않는다.
            // 그래서 기록 칸 크기가 바뀌지 않고, 🎮 조종 시작과 🔒 조종 끝이 같은 자리에 온다
            val driving = state.drive.unlocked
            val canPress = state.canCommand && !driving
            Box {
                Column(
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    modifier = Modifier.alpha(if (driving) 0f else 1f),
                ) {
                    MoreCommands(enabled = canPress, onPress = vm::press)
                    CommandButtons(enabled = canPress, onCall = vm::callCar, onStop = vm::stopCar)
                    // 🕹 조이스틱 조종 (#205): 평소엔 잠겨 있고, 조종 시작을 누르면 이 버튼 칸에 조이스틱이 나온다.
                    // 조종 시작과 조종 끝(DriveOverlay 맨 아래)은 둘 다 강제 정지 바로 위 같은 자리다
                    DrivePad(connected = canPress, onStart = vm::startDriving)
                }
                if (driving) { // 나타날 때 통통 튀는 것은 DriveOverlay가 한다
                    DriveOverlay(
                        drive = state.drive,
                        onEnd = { vm.endDriving() },
                        onInput = vm::setDriveInput,
                        modifier = Modifier.matchParentSize(),
                    )
                }
            }
            // 목록을 아래로 내려 봤어도 🛑 강제 정지는 늘 화면 맨 아래에 있다 (멈춤 명령이 가장 먼저, CLAUDE.md).
            // 보통 멈춤(✋ 멈춰)은 맨 위 📣 이리 와 옆에 있어서 여기에는 두지 않는다 (2026-12-10 사용자 결정).
            // 강제 정지: 무엇을 하든(집 가기·가져오기·팔) 멈추고, 사람이 다시 시킬 때까지 스스로 움직이지 않는다.
            // 연결이 이상해 보여도 눌러 볼 수 있게 늘 켜 둔다
            // 다른 버튼보다 크고 진한 빨강 + 굵은 글자: ✋ 멈춰(노랑)와 한눈에 다르게 (2026-12-11 사용자 결정, #254)
            Button(
                onClick = vm::emergencyStop,
                colors = ButtonDefaults.buttonColors(containerColor = CarColors.EMERGENCY, contentColor = Color.White),
                modifier = Modifier.fillMaxWidth().height(64.dp),
            ) { Text("🛑 강제 정지", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold) }
        } else {
            if (dev) {
                // 연결 안 돼 있어도 빛 신호 테스트는 쓸 수 있게 (#153, 로봇카에 명령을 보내지 않음)
                BeaconTestButton()
            }
            Text("로봇카를 켜고 찾아서 연결해 주세요.", style = MaterialTheme.typography.bodyMedium)
            CarFinder(state, vm)
        }
    }
}

/**
 * **로봇카 연결하기** (#139). 로봇카가 연결되기 전에는 탭도 없이 이 화면만 보인다. 닫는 버튼이 없다.
 * WatchOut은 로봇카와 함께 쓰는 앱이라, 로봇카 없이는 부르기·채팅·손짓·넘어짐 확인이 모두 소용없어서다.
 * 언제 보이는지는 [CarGate]가 정한다. 개발자 모드(개발자용 빌드, #254)면 보이지 않는다 — 데모카로 시험할 때.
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
 * 로봇카에 연결되지 않았으면 흐리게 둔다. 누른 결과 글은 밑에 적지 않는다(#254): 못 보냈을 때만 [CommandProblemToast]가 잠깐 띄운다.
 * 멈춰는 실수로 못 누르는 일이 없게 이리 와와 같은 크기로 나란히 둔다.
 */
@Composable
private fun CommandButtons(enabled: Boolean, onCall: () -> Unit, onStop: () -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        Button(
            onClick = onCall,
            enabled = enabled,
            colors = ButtonDefaults.buttonColors(containerColor = CarColors.CALL, contentColor = Color.White),
            modifier = Modifier.weight(1f),
        ) { Text(CarButtons.CALL.title) }
        Button(
            onClick = onStop,
            enabled = enabled,
            colors = ButtonDefaults.buttonColors(containerColor = CarColors.STOP, contentColor = Color.Black),
            modifier = Modifier.weight(1f),
        ) { Text(CarButtons.STOP.title) }
    }
}

/**
 * 명령을 못 보냈을 때(연결 안 됨·못 보냄·🛑 강제 정지 실패 "전원 스위치를 꺼 주세요")만 화면 아래에 잠깐 띄운다 (#254).
 * 같은 안내가 다시 와도 [seq]가 바뀌어 또 띄운다. 강제 정지 실패는 길게 보인다
 */
@Composable
private fun CommandProblemToast(seq: Long, message: String?) {
    val context = LocalContext.current
    LaunchedEffect(seq) {
        if (seq == 0L || !CarViewModel.isProblem(message)) return@LaunchedEffect
        val long = message == CarViewModel.ESTOP_FAILED
        Toast.makeText(context, message, if (long) Toast.LENGTH_LONG else Toast.LENGTH_SHORT).show()
    }
}

/**
 * 🎮 다른 명령 (#205·#254). 움직이기는 🕹 조이스틱이 맡는다.
 * 접지 않고 늘 2줄 2칸: [CarButtons.TOGETHER]의 🏠 집으로와 [CarButtons.FETCH_TITLE] 하나, 그 아래 [CarButtons.SHOW] 재롱 1·2 (#252)
 * (2026-12-11 사용자 결정, 🐾 이리 와(따라오기)는 2026-12-15에 뺐다). 가져오기 물건 5개는 같은 종류라 버튼 하나로 묶고, 누르면 무엇을 가져올지 고른다 ([FetchPicker]).
 * 멈춰는 여기에 없고 늘 크게 따로 있다.
 */
@Composable
private fun MoreCommands(enabled: Boolean, onPress: (CarButton) -> Unit) {
    var picking by rememberSaveable { mutableStateOf(false) }
    if (picking) {
        FetchPicker(
            onPick = {
                picking = false
                onPress(it)
            },
            onDismiss = { picking = false },
        )
    }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
            CarButtons.TOGETHER.buttons.forEach { b ->
                SmallCommandButton(b.title, enabled, Modifier.weight(1f)) { onPress(b) }
            }
            // 🐶 물어와: 바로 보낸다 (차 쪽 물어와 도구가 이 grab을 신호로 기다림, 2026-12-15 사용자 결정)
            SmallCommandButton(CarButtons.FETCH_GAME.title, enabled, Modifier.weight(1f)) { onPress(CarButtons.FETCH_GAME) }
            SmallCommandButton(CarButtons.FETCH_TITLE, enabled, Modifier.weight(1f)) { picking = true }
        }
        // 재롱잔치 (#252): 🎉 재롱 1 · 🎊 재롱 2
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
            CarButtons.SHOW.buttons.forEach { b ->
                SmallCommandButton(b.title, enabled, Modifier.weight(1f)) { onPress(b) }
            }
        }
    }
}

/**
 * 🚗 로봇카 탭 버튼 색 (#254, 2026-12-11 사용자 결정: 멈춰·강제 정지, 이리 와·조종 시작이 같은 색이라 헷갈림).
 * 파랑 계열: 이리 와 파랑 · 멈춰 노랑 · 조종 시작 초록 · 강제 정지 빨강 (2026-12-11 사용자 선택).
 */
internal object CarColors {
    /** 📣 이리 와: 파랑 */
    val CALL = Color(0xFF1565C0)

    /** ✋ 멈춰: 노랑 (글자는 검정이어야 잘 보인다) */
    val STOP = Color(0xFFF9A825)

    /** 🎮 조종 시작: 초록 */
    val DRIVE = Color(0xFF2E7D32)

    /** 🛑 강제 정지: 가장 진한 빨강 (크고 굵게) */
    val EMERGENCY = Color(0xFFC62828)
}

/** 🎮 다른 명령 한 칸 (같은 너비, 글자 두 줄까지) */
@Composable
private fun SmallCommandButton(title: String, enabled: Boolean, modifier: Modifier, onClick: () -> Unit) {
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 8.dp),
        modifier = modifier,
    ) { Text(title, maxLines = 2, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall) }
}

/** 🦾 가져오기를 누르면 뜨는 물건 고르기 ([CarButtons.FETCH]). 고르면 바로 명령을 보낸다 */
@Composable
private fun FetchPicker(onPick: (CarButton) -> Unit, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("무엇을 가져올까요?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                CarButtons.FETCH.buttons.forEach { b ->
                    OutlinedButton(onClick = { onPick(b) }, modifier = Modifier.fillMaxWidth()) { Text(b.title) }
                }
            }
        },
        confirmButton = {},
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

/**
 * 최근 일 (기록). 남은 칸을 채우고 **이 칸 안에서만** 스크롤한다 (#254). 새 기록이 맨 위에 온다.
 * 개발자 모드면 제목 줄 오른쪽에 🛠 개발용 (누르면 [DevToolsDialog]).
 */
@Composable
private fun RecentEvents(events: List<String>, dev: Boolean, onDevTools: () -> Unit, modifier: Modifier = Modifier) {
    Column(modifier) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Text("최근 일", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            if (dev) TextButton(onClick = onDevTools) { Text("🛠 개발용") }
        }
        Card(Modifier.fillMaxWidth().weight(1f)) {
            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(6.dp),
                contentPadding = PaddingValues(12.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                if (events.isEmpty()) item { Text("워치로 손짓하면 여기에 기록돼요", style = MaterialTheme.typography.bodySmall) }
                items(events) { Text(it, style = MaterialTheme.typography.bodySmall) }
            }
        }
    }
}

/**
 * 🛠 개발용 창 (개발자 모드에서만, #139·#254). 화면 칸을 차지하지 않게 창으로 띄운다.
 * 💡 빛 신호 테스트(#153), 🆘 낙상 테스트(워치 없이 #78 흐름), ⌚ 갤럭시 낙상 알림 흉내(#141: 30초 대신 5초, 삼성 SOS 안 나감).
 * 결과 글은 창 안에 바로 보인다. 빛 신호 테스트는 화면 전체가 깜빡여야 해서 누르면 창을 닫는다.
 */
@Composable
private fun DevToolsDialog(state: CarUiState, vm: CarViewModel, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("🛠 개발용") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                BeaconTestButton(onStarted = onDismiss)
                OutlinedButton(onClick = vm::testFall, modifier = Modifier.fillMaxWidth()) {
                    Text("🆘 낙상 테스트 (워치 없이)")
                }
                state.testFallMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                OutlinedButton(onClick = { vm.simulateSamsungFall(answerOk = false) }, modifier = Modifier.fillMaxWidth()) {
                    Text("⌚ 갤럭시 낙상 흉내 (응답 없음)")
                }
                OutlinedButton(onClick = { vm.simulateSamsungFall(answerOk = true) }, modifier = Modifier.fillMaxWidth()) {
                    Text("⌚ 갤럭시 낙상 흉내 (괜찮아요)")
                }
                state.samsungSimMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
    )
}

/**
 * 💡 빛 신호 테스트 (개발자 모드, #153): 로봇카에 명령 없이 폰 화면만 깜빡인다. 로봇카 빛 찾기 시험용.
 * 시간으로 꺼지지 않고, 누르거나 로봇카가 다가오면 꺼진다 (#157). 워치 도구 앱의 "빛 신호 테스트"와 같다
 */
@Composable
private fun BeaconTestButton(onStarted: () -> Unit = {}) {
    OutlinedButton(
        onClick = {
            PhoneBeacon.shared.startTest()
            onStarted()
        },
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text("💡 빛 신호 테스트 (명령 안 보냄)")
    }
}

/**
 * 폰 ↔ 로봇카 연결 상태. 이름과 상태를 한 줄로 보이고, 그 아래에는 상태 이름과 다른 말(로봇카가 알려 준 일 등)만 적는다.
 *
 * @param speakerOn 로봇카 소리 안내가 켜져 있나. [onOpenSpeaker]가 있고 연결됐으면 오른쪽에 🔊/🔇 버튼 (누르면 소리 창, #254)
 */
@Composable
private fun LinkCard(
    link: CarLinkState,
    onDisconnect: (() -> Unit)?,
    onRetry: () -> Unit,
    speakerOn: Boolean = true,
    speakerVolume: Int = CarProtocol.SPEAKER_VOLUME_DEFAULT,
    onOpenSpeaker: (() -> Unit)? = null,
) {
    var help by remember { mutableStateOf(false) }
    if (help) ConnectHelpDialog(onDismiss = { help = false })
    Card(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(LinkCardText.title(link), style = MaterialTheme.typography.titleMedium)
                LinkCardText.detail(link)?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
                // 연결이 안 될 때 (#138): 로봇카가 켜졌는지·같은 Wi-Fi인지 확인하고 바로 다시 시도할 수 있게
                if (link.state == LinkState.ERROR) {
                    Text("로봇카가 켜져 있고 폰과 같은 Wi-Fi인지 확인해 주세요", style = MaterialTheme.typography.bodySmall)
                    OutlinedButton(onClick = onRetry) { Text("다시 시도") }
                }
            }
            if (link.state == LinkState.CONNECTED && onOpenSpeaker != null) {
                TextButton(onClick = onOpenSpeaker) {
                    Text(if (speakerOn) "🔊 $speakerVolume%" else "🔇 꺼짐")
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

/**
 * 🔊 로봇카 소리 창 (#254): 켜기·끄기 스위치 + 크기 막대(5~100%, 5%씩) + −/＋ 버튼.
 * 막대는 끄는 동안 글자만 바꾸고 **손을 뗄 때 한 번** 로봇카에 보낸다(retained, 끄는 동안 메시지를 쏟지 않게).
 * 100%도 차가 스피커 보호 상한(0.8배)을 넘지 않게 자른다. 꺼 둔 채 크기를 바꾸면 켠다.
 */
@Composable
private fun SpeakerDialog(on: Boolean, volume: Int, onSetOn: (Boolean) -> Unit, onSetVolume: (Int) -> Unit, onDismiss: () -> Unit) {
    // 끄는 동안의 값. 로봇카에 보낸 값(volume)이 바뀌면 그 값으로 맞춘다
    var dragging by remember(volume) { mutableFloatStateOf(volume.toFloat()) }
    val shown = CarProtocol.speakerVolumeStep(dragging.roundToInt())
    val min = CarProtocol.SPEAKER_VOLUME_MIN
    val max = CarProtocol.SPEAKER_VOLUME_MAX
    val step = CarProtocol.SPEAKER_VOLUME_STEP
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("🔊 로봇카 소리") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                    Text("펫 소리 내기", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                    Switch(checked = on, onCheckedChange = onSetOn)
                }
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                    Text("크기", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                    Text(if (on) "$shown%" else "$shown% (꺼짐)", style = MaterialTheme.typography.titleMedium)
                }
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                    TextButton(onClick = { onSetVolume(shown - step) }, enabled = shown > min) { Text("−") }
                    Slider(
                        value = dragging,
                        onValueChange = { dragging = it },
                        onValueChangeFinished = { onSetVolume(shown) },
                        valueRange = min.toFloat()..max.toFloat(),
                        steps = (max - min) / step - 1,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = { onSetVolume(shown + step) }, enabled = shown < max) { Text("＋") }
                }
                Text("다음 소리부터 바뀌어요", style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
    )
}

/** 연결 상자의 글자 (안드로이드 없이 JUnit으로 시험한다) */
internal object LinkCardText {
    fun title(link: CarLinkState): String = when (link.state) {
        LinkState.OFF -> "🚗 연결 안 됨"
        LinkState.CONNECTING -> "🚗 ${link.car?.name} 연결 중…"
        LinkState.CONNECTED -> "🚗 ${link.car?.name} 연결됨 ✓"
        LinkState.ERROR -> "🚗 ${link.car?.name} 연결 끊김 (다시 연결 중)"
    }

    /**
     * 제목 아래 한 줄. 제목과 같은 말("연결됨", "연결 중…")이면 다시 적지 않는다(null).
     * 로봇카가 알려 준 일("사용자에게 가는 중")이나 끊긴 까닭은 적는다. 연결 안 됨(OFF)이면 늘 null
     */
    fun detail(link: CarLinkState): String? {
        if (link.state == LinkState.OFF) return null
        val message = link.message.trim()
        if (message.isEmpty() || message.trimEnd('…', '.') == link.state.label) return null
        return message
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
