// 사용자 화면 중 로봇카·내 제스처 쪽: 로봇카 연결 상태와 최근 기록(CarScreen), 내 제스처 목록·화면 볼 때만(#141),
// 워치에서 제스처 등록(개발자 모드), 폰에서 시작한 제스처 등록 오버레이(RemoteRegOverlay).
// 낙상 화면은 FallScreens.kt.
package com.watchout.wear.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.CompactChip
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.ToggleChip
import androidx.wear.compose.material.ToggleChipDefaults
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.GesturePresets
import com.watchout.gesture.RegPhase
import com.watchout.gesture.RegState
import com.watchout.gesture.WatchLink
import com.watchout.wear.core.WatchState
import com.watchout.wear.core.WatchViewModel
import com.watchout.wear.core.WatchViewModel.RegPhase as LocalRegPhase
import com.watchout.wear.core.connectionSummary
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

// ── 로봇카 연결 ──

@Composable
fun CarScreen(vm: WatchViewModel) {
    // 처음 들어올 때 한 번 묻는다
    // - 알림: 감지 중 알림·낙상 알림 (안드로이드 13+)
    // - 심박: 제스처 인식에 심박 광센서(PPG)를 쓴다. 거절하면 가속도·자이로만으로 인식한다
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }
    LaunchedEffect(Unit) {
        val asks = buildList {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(Manifest.permission.POST_NOTIFICATIONS)
            add(heartRatePermission())
        }
        permissions.launch(asks.toTypedArray())
    }
    val connected = WatchState.connection != WatchState.Connection.OFF

    // 로봇카 찾기·연결은 폰 앱에서 한다. 워치는 상태만 보여준다.
    ListScreen {
        item { Text("🚗 로봇카", style = MaterialTheme.typography.title3) }
        // 도구 앱이 데이터를 모으는 동안은 제스처·낙상 감지를 쉰다 (#236, CollectPauseStore)
        WatchState.collectPausedUntil?.let { until ->
            item {
                Text(
                    "📋 데이터 모으는 중\n제스처·낙상 감지 멈춤 (${SimpleDateFormat("HH:mm", Locale.ROOT).format(Date(until))}까지)",
                    style = MaterialTheme.typography.caption2,
                    color = Orange,
                    textAlign = TextAlign.Center,
                )
            }
        }
        if (!connected) {
            item {
                Text(
                    "연결 안 됨\n\n폰 앱 → 🚗 로봇카에서\n연결해 주세요",
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.body2,
                )
            }
            return@ListScreen
        }
        item {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(WatchState.carName ?: "", fontWeight = FontWeight.Bold)
                Text(
                    WatchState.connectionSummary(),
                    color = if (WatchState.connection == WatchState.Connection.CONNECTED) Blue else Orange,
                    style = MaterialTheme.typography.caption1,
                    textAlign = TextAlign.Center,
                )
                if (WatchState.carStatus.isNotEmpty()) {
                    Text("차: ${WatchState.carStatus}", style = MaterialTheme.typography.caption2, textAlign = TextAlign.Center)
                }
                if (vm.fallDetectionOn && WatchState.collectPausedUntil == null) {
                    Text(
                        "🛡 낙상 감지 중 · 넘어지면 바로 물어볼게요",
                        style = MaterialTheme.typography.caption3,
                        color = Color.Gray,
                        textAlign = TextAlign.Center,
                    )
                }
            }
        }
        // ----- 버튼으로 명령 보내기 (폰을 거쳐 로봇카로, 2026-12-15 사용자 결정: 모든 버튼, 늘 보임) -----
        // 버튼 목록은 폰과 같은 [CarButtons]. 📣 이리 와 · ✋ 멈춰는 맨 위에 크게, 나머지는 묶음별로
        val canSend = WatchState.connection == WatchState.Connection.CONNECTED
        listOf(CarButtons.CALL, CarButtons.STOP).forEach { b ->
            item {
                Chip(
                    onClick = { vm.press(b) },
                    label = { Text(b.title, fontWeight = FontWeight.Bold) },
                    colors = ChipDefaults.primaryChipColors(backgroundColor = if (b === CarButtons.STOP) Orange else Blue),
                    enabled = canSend,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
        CarButtons.WATCH_GROUPS.forEach { group ->
            item { Text(group.title, style = MaterialTheme.typography.caption2, color = Color.Gray) }
            group.buttons.forEach { b ->
                item {
                    CompactChip(onClick = { vm.press(b) }, label = { Text(b.title) }, enabled = canSend)
                }
            }
        }
        item { EventLog() }
    }
}

@Composable
private fun EventLog() {
    Column(modifier = Modifier.padding(top = 4.dp)) {
        if (WatchState.events.isEmpty()) {
            Text("제스처를 하면 여기에 기록돼요", style = MaterialTheme.typography.caption3, color = Color.Gray)
        }
        WatchState.events.take(5).forEach {
            Text(it, style = MaterialTheme.typography.caption3)
        }
    }
}

// ── 내 제스처 ──

@Composable
fun GesturesScreen(vm: WatchViewModel, onNew: () -> Unit) {
    ListScreen {
        item { Text("✋ 내 제스처", style = MaterialTheme.typography.title3) }
        item {
            // 손목을 들어 화면을 볼 때만 제스처를 받기 (평소 손짓으로 잘못 부르는 일 줄이기)
            ToggleChip(
                modifier = Modifier.fillMaxWidth(),
                checked = vm.gestureScreenOnly,
                onCheckedChange = { vm.toggleGestureScreenOnly() },
                label = { Text("화면 볼 때만") },
                secondaryLabel = { Text(if (vm.gestureScreenOnly) "손목을 들어 화면이 켜졌을 때만" else "화면이 꺼져 있어도 알아들어요") },
                toggleControl = { Icon(ToggleChipDefaults.switchIcon(vm.gestureScreenOnly), null) },
            )
        }
        vm.gestures.forEach { g ->
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text(g.name) },
                    secondaryLabel = { Text("→ ${g.command.label} · 시연 ${g.templates.size}번") },
                    onClick = { },
                    colors = ChipDefaults.secondaryChipColors(),
                )
            }
            item { CompactChip(onClick = { vm.delete(g.id) }, label = { Text("‘${g.name}’ 삭제") }) }
        }
        item {
            Text(
                "새 제스처는 폰 앱 → ✋ 제스처에서 등록해요",
                style = MaterialTheme.typography.caption3,
                color = Blue,
                textAlign = TextAlign.Center,
            )
        }
        if (vm.devMode) {
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("+ 워치에서 등록 (개발자)") },
                    secondaryLabel = { Text("같은 동작 5번 시연") },
                    onClick = onNew,
                    colors = ChipDefaults.secondaryChipColors(),
                )
            }
        }
    }
}

/** 이름(추천 명령 포함)과 명령을 고른다. 고른 뒤 등록 화면으로 간다 */
@Composable
fun NewGestureScreen(onPick: (name: String, command: CarCommand) -> Unit) {
    ListScreen {
        item { Text("어떤 제스처인가요?", style = MaterialTheme.typography.caption1) }
        GesturePresets.GROUPS.forEach { (group, presets) ->
            item { Text(group, style = MaterialTheme.typography.caption2, color = Color.Gray) }
            presets.forEach { (name, cmd) ->
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(name) },
                        secondaryLabel = { Text("→ ${cmd.label}") },
                        onClick = { onPick(name, cmd) },
                    )
                }
            }
        }
    }
}

@Composable
fun RegisterGestureScreen(vm: WatchViewModel, name: String, command: CarCommand, onDone: () -> Unit) {
    KeepScreenOn()
    DisposableEffect(Unit) {
        vm.beginRegistration()
        onDispose { vm.endRegistration() }
    }
    val phase = vm.regPhase
    val count = vm.regShapes.size
    ListScreen {
        item { Text(name, style = MaterialTheme.typography.title3, textAlign = TextAlign.Center) }
        item { Text("→ ${command.label}", style = MaterialTheme.typography.caption2, color = Blue) }
        item {
            Text(
                "'시연'을 누르고 3초 뒤 '● 지금!'이 뜨면 동작을 한 번 하세요. ${WatchLink.GOOD_SAMPLES}번 반복",
                style = MaterialTheme.typography.caption3,
                color = Color.Gray,
                textAlign = TextAlign.Center,
            )
        }
        item { Text("$count / ${WatchLink.GOOD_SAMPLES}", fontSize = 28.sp, fontWeight = FontWeight.Bold) }
        item {
            when (phase) {
                is LocalRegPhase.Countdown -> Text("${phase.secondsLeft}", fontSize = 32.sp)
                LocalRegPhase.Recording -> Text("● 지금!", color = Red, style = MaterialTheme.typography.title2)
                LocalRegPhase.Saved -> Button(onClick = onDone) { Text("완료") }
                else -> Button(onClick = vm::recordSample, colors = ButtonDefaults.primaryButtonColors()) { Text("시연") }
            }
        }
        item {
            val msg = when (phase) {
                is LocalRegPhase.Added -> "${phase.count}번째 저장 ✓"
                is LocalRegPhase.Failed -> phase.reason
                LocalRegPhase.Saved -> "등록했어요! 로봇카에 연결하면 바로 써요"
                else -> ""
            }
            Text(msg, style = MaterialTheme.typography.caption2, textAlign = TextAlign.Center)
        }
        // 등록 품질 (#291): 예상 인식·비슷한 제스처·광센서 흔들림
        if (vm.regNote.isNotEmpty() && phase !is LocalRegPhase.Countdown && phase != LocalRegPhase.Recording) {
            item { Text(vm.regNote, style = MaterialTheme.typography.caption3, color = Color(0xFFFFD54F), textAlign = TextAlign.Center) }
        }
        if (count >= WatchLink.MIN_SAMPLES && phase != LocalRegPhase.Saved) {
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("저장하기") },
                    secondaryLabel = { Text(if (count < WatchLink.GOOD_SAMPLES) "더 하면 더 정확해요" else "충분해요") },
                    onClick = { vm.saveGesture(name, command) },
                    colors = ChipDefaults.primaryChipColors(),
                )
            }
        }
    }
}

// ── 폰에서 시작한 제스처 등록 ──

/**
 * 폰에서 시작한 제스처 등록 화면. 버튼은 폰에 있고, 워치는 지금 단계만 크게 보여준다.
 * (워치를 찬 손은 동작만 하면 된다)
 */
@Composable
fun RemoteRegOverlay(reg: RegState) {
    Box(
        modifier = Modifier.fillMaxSize().background(Color(0xFF0B2545)).padding(20.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("✋ ${reg.name}", style = MaterialTheme.typography.caption1, color = Color.White, textAlign = TextAlign.Center)
            when (reg.phase) {
                RegPhase.COUNTDOWN -> Text("${reg.secondsLeft}", fontSize = 48.sp, fontWeight = FontWeight.Bold, color = Color.White)
                RegPhase.RECORDING -> Text("● 지금!", fontSize = 30.sp, fontWeight = FontWeight.Bold, color = Red)
                else -> Text(
                    "${reg.count} / ${WatchLink.GOOD_SAMPLES}",
                    fontSize = 32.sp,
                    fontWeight = FontWeight.Bold,
                    color = Color.White,
                )
            }
            Text(
                when (reg.phase) {
                    RegPhase.READY -> "폰에서 '시연'을 누르세요"
                    RegPhase.COUNTDOWN -> "준비하세요"
                    RegPhase.RECORDING -> "동작을 한 번 하세요"
                    else -> reg.message
                },
                style = MaterialTheme.typography.caption2,
                color = Color.White,
                textAlign = TextAlign.Center,
            )
            // 등록 품질 (#291). 자세한 것은 폰 화면에
            if (reg.note.isNotEmpty() && !reg.busy) {
                Text(reg.note, style = MaterialTheme.typography.caption3, color = Color(0xFFFFD54F), textAlign = TextAlign.Center)
            }
        }
    }
}
