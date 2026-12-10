// "WatchOut 도구" 앱의 "📋 데이터 모으기"(#236) 화면: 지금 기록 상태를 보여 주고, 낙상 시연 기록을 워치에서 시작·표시·끝낸다.
// 일상·제스처 기록은 PC 도구(tools/collect)가 adb로 시작한다. 그 기록도 여기서 보이고 [끝]으로 끝낼 수 있다.
package com.watchout.wear.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.watchout.gesture.CollectKind
import com.watchout.gesture.CollectProtocol
import com.watchout.gesture.WearingHand
import com.watchout.wear.HandPref
import com.watchout.wear.collect.CollectSession
import com.watchout.wear.core.Haptics
import kotlinx.coroutines.delay
import java.util.Locale

/**
 * 데이터 모으기 화면.
 *
 * - 쉬는 중: 큰 [🆘 낙상 시연 시작] 버튼(종류 fall). 일상·제스처는 PC 도구에서 시작한다.
 * - 기록 중(워치·PC 어디서 시작했든): 종류·지난 시간·표시 수. 낙상 시연이면 큰 [지금 넘어집니다]
 *   (표시 `fall_demo` + 짧은 진동)와 [끝], 그 밖에는 [끝]만.
 *
 * 화면을 나가도 기록은 계속된다(포그라운드 서비스). 끝내려면 [끝] 또는 PC의 STOP.
 */
@Composable
fun CollectDataScreen() {
    val context = LocalContext.current
    val active = CollectSession.active
    var error by remember { mutableStateOf<String?>(null) }

    // "기록 중" 알림을 보이려면 안드로이드 13+에서 알림 허용이 필요하다. 거절해도 기록은 된다
    val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    // 지난 시간: 1초마다 다시 그린다
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(active?.fileName) {
        while (active != null) {
            now = System.currentTimeMillis()
            delay(1000)
        }
    }

    // 낙상 시연 중에는 버튼을 바로 누를 수 있게 화면을 켜 둔다
    if (active?.kind == CollectKind.FALL) KeepScreenOn()

    ListScreen {
        item { Text("📋 데이터 모으기", style = MaterialTheme.typography.title3) }
        if (active == null) {
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth().height(72.dp),
                    label = { Text("🆘 낙상 시연 시작", style = MaterialTheme.typography.title3) },
                    onClick = {
                        error = CollectSession.start(context, CollectKind.FALL, HandPref.get(context))
                    },
                    colors = ChipDefaults.primaryChipColors(backgroundColor = Red),
                )
            }
            item {
                Text(
                    "일상·제스처 기록은 PC 도구에서 시작",
                    style = MaterialTheme.typography.caption2,
                    color = Color.Gray,
                    textAlign = TextAlign.Center,
                )
            }
            error?.let { item { Text("⚠ $it", color = WarnPink, textAlign = TextAlign.Center) } }
            CollectSession.lastFile?.let { file ->
                item { Text("마지막: $file", style = MaterialTheme.typography.caption3, color = Color.DarkGray) }
            }
            return@ListScreen
        }

        item {
            Text(
                "● 기록 중 · ${active.kind.label}",
                color = Red,
                style = MaterialTheme.typography.title3,
                textAlign = TextAlign.Center,
            )
        }
        item {
            Text(
                "${elapsedText(now - active.startedMs)} · 표시 ${active.marks}개 · ${handText(active.hand)}",
                style = MaterialTheme.typography.body2,
                textAlign = TextAlign.Center,
            )
        }
        if (active.kind == CollectKind.FALL) {
            item {
                Chip(
                    modifier = Modifier.fillMaxWidth().height(80.dp),
                    label = { Text("지금 넘어집니다", style = MaterialTheme.typography.title2) },
                    onClick = {
                        if (CollectSession.mark(CollectProtocol.MARK_FALL_DEMO)) Haptics.oneShot(context, 80)
                    },
                    colors = ChipDefaults.primaryChipColors(backgroundColor = Red),
                )
            }
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("끝") },
                onClick = { CollectSession.stop(context) },
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item { Text(active.fileName, style = MaterialTheme.typography.caption3, color = Color.DarkGray) }
    }
}

/** 지난 시간 "3:07" 또는 "1:02:03" */
private fun elapsedText(ms: Long): String {
    val total = (ms / 1000).coerceAtLeast(0)
    val h = total / 3600
    val m = total % 3600 / 60
    val s = total % 60
    return if (h > 0) String.format(Locale.ROOT, "%d:%02d:%02d", h, m, s) else String.format(Locale.ROOT, "%d:%02d", m, s)
}

private fun handText(hand: WearingHand) = if (hand == WearingHand.LEFT) "왼손" else "오른손"
