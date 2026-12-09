// 낙상 화면: 개발자 모드 낙상 감지 설정·테스트(FallScreen)와, 어느 화면에서든 위에 덮는
// "괜찮으세요?" 카운트다운·확인 중·결과 오버레이(FallOverlay) (#45, #138, #141).
package com.watchout.wear.ui

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.net.toUri
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.CompactButton
import androidx.wear.compose.material.CompactChip
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.ToggleChip
import androidx.wear.compose.material.ToggleChipDefaults
import com.watchout.gesture.FallCoordinator
import com.watchout.gesture.SamsungFallWatcher
import com.watchout.wear.core.WatchState
import com.watchout.wear.core.WatchViewModel
import com.watchout.wear.core.FallFlow
import com.watchout.wear.demo.SamsungFallListener

// ── 낙상 감지 설정 (개발자 모드) ──

@Composable
fun FallScreen(vm: WatchViewModel) {
    val detecting = WatchState.detecting
    ListScreen {
        item { Text("🆘 낙상 감지", style = MaterialTheme.typography.title3) }
        item {
            ToggleChip(
                modifier = Modifier.fillMaxWidth(),
                checked = vm.fallDetectionOn,
                onCheckedChange = { vm.toggleFallDetection() },
                label = { Text("낙상 감지") },
                secondaryLabel = { Text(if (vm.fallDetectionOn) "켜짐" else "꺼짐") },
                toggleControl = { Icon(ToggleChipDefaults.switchIcon(vm.fallDetectionOn), null) },
            )
        }
        item {
            // 학습한 낙상 모델 (#163): 충격 2.8초 뒤 점수가 높으면 묻지 않고 로봇카가 보러 온다
            ToggleChip(
                modifier = Modifier.fillMaxWidth(),
                checked = vm.fallModelOn,
                onCheckedChange = { vm.toggleFallModel() },
                label = { Text("🧠 학습 모델로 보러 오기") },
                secondaryLabel = { Text(if (vm.fallModelOn) "넘어진 것 같으면 조용히 와요" else "꺼짐 (점수만 기록)") },
                toggleControl = { Icon(ToggleChipDefaults.switchIcon(vm.fallModelOn), null) },
            )
        }
        item {
            // 갤럭시 워치 기본 낙상 감지와 연동 (#45): 알림 접근을 허용해야 삼성 "넘어지셨나요?"를 받을 수 있다
            val context = LocalContext.current
            val allowed = remember { SamsungFallListener.isAllowed(context) }
            Text(
                if (allowed) "✅ 갤럭시 낙상 감지 연동 켜짐" else "⚠ 갤럭시 낙상 감지 연동: 알림 접근 허용 필요",
                style = MaterialTheme.typography.caption2,
                color = if (allowed) Blue else Orange,
                textAlign = TextAlign.Center,
            )
        }
        item {
            // "다른 앱 위에 표시" (#138): 허용돼야 시계 화면·꺼진 화면에서도 "괜찮으세요?"가 앞으로 나온다
            val context = LocalContext.current
            var canFront by remember { mutableStateOf(FallFlow.canBringToFront(context)) }
            LifecycleResumeEffect(Unit) {
                canFront = FallFlow.canBringToFront(context)
                onPauseOrDispose { }
            }
            if (canFront) {
                Text("✅ 낙상 때 화면 띄우기 허용됨", style = MaterialTheme.typography.caption2, color = Blue, textAlign = TextAlign.Center)
            } else {
                CompactChip(
                    onClick = {
                        runCatching {
                            context.startActivity(
                                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, "package:${context.packageName}".toUri())
                                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                            )
                        }
                    },
                    label = { Text("⚠ 낙상 때 화면 띄우기 허용") },
                )
            }
        }
        item {
            // 삼성 안전 앱의 낙상 감지 설정 화면을 바로 연다 (켜기·긴급 연락처 확인)
            val context = LocalContext.current
            CompactChip(
                onClick = {
                    runCatching {
                        context.startActivity(
                            Intent("com.samsung.android.watch.safety_assistance.action.OPEN_FD")
                                .setPackage(SamsungFallWatcher.SAFETY_PKG)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                        )
                    }
                },
                label = { Text("갤럭시 낙상 감지 설정 열기") },
            )
        }
        item {
            Text(
                "넘어짐이 감지되면 10초 동안 '괜찮으세요?'를 묻고, 대답이 없으면 로봇카가 가서 카메라로 확인한 뒤 보호자에게 알려요.",
                style = MaterialTheme.typography.caption3,
                color = Color.Gray,
                textAlign = TextAlign.Center,
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("낙상 테스트") },
                // 로봇카가 없어도 폰까지는 간다 (폰이 "로봇카 연결 안 됨"을 알려 준다, #215)
                secondaryLabel = { Text(if (detecting) "넘어진 것처럼 시작" else "낙상 감지가 꺼져 있어요") },
                onClick = vm::testFall,
                enabled = detecting,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
    }
}

// ── 낙상 오버레이 ──

/** 낙상 의심·결과를 화면 전체로 덮어 보여준다. (앱을 열었을 때) */
@Composable
fun FallOverlay(fall: FallCoordinator.Screen, onOk: () -> Unit) {
    val bg = when (fall.phase) {
        FallCoordinator.Phase.ASKING -> Color(0xFF8B0000)
        FallCoordinator.Phase.CONFIRMED, FallCoordinator.Phase.FAILED -> Color(0xFF5D1F00)
        else -> Color(0xFF102A43)
    }
    Box(
        modifier = Modifier.fillMaxSize().background(bg).padding(24.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(fall.message, style = MaterialTheme.typography.title2, textAlign = TextAlign.Center, color = Color.White)
            when (fall.phase) {
                FallCoordinator.Phase.ASKING -> {
                    Text("${fall.secondsLeft}", fontSize = 40.sp, fontWeight = FontWeight.Bold, color = Color.White)
                    Button(
                        onClick = onOk,
                        modifier = Modifier.fillMaxWidth(0.7f),
                        colors = ButtonDefaults.buttonColors(backgroundColor = Color.White, contentColor = Color.Black),
                    ) { Text("괜찮아요") }
                    // 화면을 누르기 어려울 때 (#141)
                    Text("손목을 빠르게 두 번 돌려도 돼요", color = Color.White, style = MaterialTheme.typography.caption3, textAlign = TextAlign.Center)
                }
                FallCoordinator.Phase.SENDING, FallCoordinator.Phase.SENT -> {
                    Text("잠시만 기다려 주세요", color = Color.White, style = MaterialTheme.typography.caption1)
                    // 화면만 닫는다. 로봇카 확인은 계속된다 (#138: 답이 안 오면 화면이 영영 남던 문제)
                    CompactButton(onClick = onOk) { Text("닫기", style = MaterialTheme.typography.caption2) }
                }
                FallCoordinator.Phase.CANCELLED -> Unit
                else -> Button(onClick = onOk) { Text("닫기") }
            }
        }
    }
}
