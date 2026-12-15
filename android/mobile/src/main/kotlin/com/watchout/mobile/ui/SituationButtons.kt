// 보호자 [✅ 상황 종료]·[🚑 직접 신고] 버튼 (#275): 🔔 알림 카드와 📹 실시간 영상 화면이 같이 쓴다.
// 누르면 한 번 더 묻고, 확인하면 onConfirm. 기록·로봇카 집 보내기는 GuardianHomeViewModel.closeSituation과 환자 폰이 한다.
package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.watchout.mobile.alert.CloseReason

/**
 * [✅ 상황 종료] · [🚑 직접 신고] 두 버튼. 실수로 로봇카를 움직이거나 신고를 남기지 않게 한 번 더 묻는다.
 * 직접 신고도 **실제 119에는 연락하지 않는다**: 알림에 "신고함(시뮬레이션)"으로 남기기만 한다 (CLAUDE.md).
 *
 * @param busy 서버 응답을 기다리는 중 (두 번 누르지 않게 버튼을 끈다)
 * @param dark 영상 화면처럼 검은 바탕 위
 */
@Composable
fun SituationButtons(
    name: String,
    busy: Boolean,
    onConfirm: (CloseReason) -> Unit,
    modifier: Modifier = Modifier,
    dark: Boolean = false,
) {
    var asking by rememberSaveable { mutableStateOf<CloseReason?>(null) }
    Row(modifier, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(
            onClick = { asking = CloseReason.ENDED },
            enabled = !busy,
            modifier = Modifier.weight(1f),
            colors = if (dark) ButtonDefaults.outlinedButtonColors(contentColor = Color.White) else ButtonDefaults.outlinedButtonColors(),
        ) { Text(if (busy) "보내는 중…" else "✅ 상황 종료") }
        Button(
            onClick = { asking = CloseReason.REPORTED },
            enabled = !busy,
            modifier = Modifier.weight(1f),
            colors = ButtonDefaults.buttonColors(
                containerColor = MaterialTheme.colorScheme.error,
                contentColor = MaterialTheme.colorScheme.onError,
            ),
        ) { Text("🚑 직접 신고") }
    }
    asking?.let { reason ->
        val (title, text, ok) = when (reason) {
            CloseReason.ENDED -> Triple(
                "상황을 종료할까요?",
                "${name}님이 괜찮다면 눌러 주세요. 실시간 영상을 끄고, 로봇카는 팔을 접고 집으로 돌아가요. ${name}님 폰에도 알려요.",
                "상황 종료",
            )
            CloseReason.REPORTED -> Triple(
                "119에 신고했다고 남길까요?",
                "데모라서 실제 119에는 연락하지 않아요 (시뮬레이션). 알림에 신고 기록을 남기고, 로봇카는 팔을 접고 집으로 돌아가요.",
                "신고 기록 남기기",
            )
        }
        AlertDialog(
            onDismissRequest = { asking = null },
            title = { Text(title) },
            text = { Text(text) },
            confirmButton = {
                TextButton(onClick = {
                    asking = null
                    onConfirm(reason)
                }) { Text(ok) }
            },
            dismissButton = { TextButton(onClick = { asking = null }) { Text("취소") } },
        )
    }
}
