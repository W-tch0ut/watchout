// "WatchOut 도구" 앱(src/tools, #180)의 제스처 도구 화면 (#41): 실시간 인식(RecognizeScreen), 녹화할 동작 고르기(CollectScreen),
// 3초 카운트다운 → 2.5초 녹화(RecordScreen). 상태와 동작은 GestureToolViewModel에 있다.
package com.watchout.wear.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.watchout.gesture.Gesture
import com.watchout.gesture.GestureResult
import com.watchout.wear.GestureToolViewModel
import com.watchout.wear.LiveMotion
import com.watchout.wear.RecordPhase
import java.util.Locale

/** 화면에 같이 보여줄 그림 문자 */
val Gesture.emoji: String
    get() = when (this) {
        Gesture.ROTATE_CW -> "↻"
        Gesture.ROTATE_CCW -> "↺"
        Gesture.PUSH -> "⬆"
        Gesture.PULL -> "⬇"
        Gesture.SWING_LEFT -> "⬅"
        Gesture.SWING_RIGHT -> "➡"
        Gesture.PRESS_DOWN -> "✋"
        Gesture.IDLE -> "·"
    }

// ── 실시간 인식 ──

@Composable
fun RecognizeScreen(vm: GestureToolViewModel) {
    KeepScreenOn()
    DisposableEffect(Unit) {
        vm.startRecognizing()
        onDispose { vm.stopRecognizing() }
    }
    ListScreen {
        item { ResultCard(vm.lastResult) }
        item { LiveLine(vm.live) }
        if (vm.history.size > 1) {
            item { Text("최근", style = MaterialTheme.typography.caption2, color = Color.Gray) }
            items(vm.history.size - 1) { i ->
                val r = vm.history[i + 1]
                Text(
                    "${r.gesture.emoji} ${r.gesture.label}  ${percent(r.confidence)}",
                    style = MaterialTheme.typography.caption1,
                )
            }
        }
    }
}

/**
 * 지금 센서 값 한 줄. 동작 시작 기준(회전 1.5, 가속 3.0)을 넘으면 주황색으로 바뀐다.
 * 숫자가 안 바뀌면 센서가 안 들어오는 것이고, 움직여도 주황색이 안 되면 기준이 너무 높은 것이다.
 */
@Composable
private fun LiveLine(live: LiveMotion) {
    val moving = live.gyro > 1.5f || live.accelOffGravity > 3.0f
    Text(
        String.format(Locale.ROOT, "지금 회전 %.1f · 가속 %.1f · #%d", live.gyro, live.accelOffGravity, live.samples),
        style = MaterialTheme.typography.caption3,
        color = if (moving) Orange else Color.Gray,
    )
}

@Composable
private fun ResultCard(result: GestureResult?) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        if (result == null) {
            Text("제스처를 해보세요", style = MaterialTheme.typography.title3)
            Spacer(Modifier.height(4.dp))
            Text("갔다가 돌아오는 동작 한 번", style = MaterialTheme.typography.caption2, color = Color.Gray)
            return
        }
        val recognized = result.gesture != Gesture.IDLE
        Text(result.gesture.emoji, fontSize = 40.sp)
        Text(
            if (recognized) result.gesture.label else "모르겠어요",
            style = MaterialTheme.typography.title2,
            fontWeight = FontWeight.Bold,
            color = if (recognized) Blue else Color.Gray,
        )
        Text("확신 ${percent(result.confidence)}", style = MaterialTheme.typography.caption1)
        // 규칙을 조정할 때 보는 숫자: 손목 회전량(rad)과 축별 최대 가속도(m/s²)
        val f = result.features
        Text(
            String.format(
                Locale.ROOT,
                "회전 %.2f  가속 %.1f/%.1f/%.1f  %dms",
                f.rotation.x, f.linearPeak.x, f.linearPeak.y, f.linearPeak.z, f.durationMs,
            ),
            style = MaterialTheme.typography.caption3,
            color = Color.Gray,
        )
    }
}

// ── 데이터 모으기 ──

@Composable
fun CollectScreen(vm: GestureToolViewModel, onPick: (Gesture) -> Unit) {
    ListScreen {
        item { Text("어떤 동작을 녹화할까요?", style = MaterialTheme.typography.caption1) }
        Gesture.entries.forEach { g ->
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("${g.emoji} ${g.label}") },
                    secondaryLabel = { Text("${vm.counts[g] ?: 0}개 모음") },
                    onClick = { onPick(g) },
                    colors = if (g == Gesture.IDLE) ChipDefaults.secondaryChipColors() else ChipDefaults.primaryChipColors(),
                )
            }
        }
        item {
            Text(
                "저장 위치\n${vm.storagePath}",
                style = MaterialTheme.typography.caption3,
                color = Color.Gray,
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
fun RecordScreen(vm: GestureToolViewModel, label: Gesture) {
    KeepScreenOn()
    DisposableEffect(label) {
        vm.enterRecordScreen()
        onDispose { vm.leaveRecordScreen() }
    }
    val phase = vm.recordPhase
    ListScreen {
        item { Text("${label.emoji} ${label.label}", style = MaterialTheme.typography.title3) }
        item {
            Text(
                label.howTo,
                style = MaterialTheme.typography.caption2,
                color = Color.Gray,
                textAlign = TextAlign.Center,
            )
        }
        item {
            when (phase) {
                is RecordPhase.Countdown -> Text("${phase.secondsLeft}", fontSize = 40.sp, fontWeight = FontWeight.Bold)
                RecordPhase.Recording -> Text("● 지금 동작!", color = Red, style = MaterialTheme.typography.title2)
                else -> Button(
                    onClick = { vm.record(label) },
                    colors = ButtonDefaults.primaryButtonColors(),
                ) { Text("녹화") }
            }
        }
        item {
            val status = when (phase) {
                is RecordPhase.Saved -> "저장됨 ✓ (${phase.count}개)"
                is RecordPhase.Failed -> "실패: ${phase.reason}"
                RecordPhase.Ready -> "${vm.counts[label] ?: 0}개 모음 · 진동 후 2.5초 녹화"
                else -> ""
            }
            Text(status, style = MaterialTheme.typography.caption2, textAlign = TextAlign.Center)
        }
        if (phase is RecordPhase.Saved) {
            item {
                Row(horizontalArrangement = Arrangement.Center) {
                    CompactChip(
                        onClick = { vm.deleteLatest(label) },
                        label = { Text("방금 것 지우기") },
                        colors = ChipDefaults.secondaryChipColors(),
                    )
                }
            }
        }
    }
}

// ── 내부 도움 함수 ──

private fun percent(v: Float) = "${(v * 100).toInt()}%"
