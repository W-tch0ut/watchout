// 🆘 빨간 낙상 화면 (#275, 2026-12-15 사용자 결정): 낙상이 감지되면 앱 화면 대신 이 화면으로 넘어간다.
// 환자 폰([PatientFallAlarm], MainActivity가 모든 화면 위에 그림)과 보호자 🔔 알림 탭(GuardianHomeScreen)이 같이 쓴다.
// 아래 [✅ 상황 종료]·[🚑 직접 신고]는 한 번 더 묻는다. 직접 신고도 실제 119에는 연락하지 않는다 (시뮬레이션).
package com.watchout.mobile.ui

import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.AppContainer
import com.watchout.mobile.alert.CloseReason
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** 낙상 화면 바탕 빨강 */
private val AlarmRed = Color(0xFFC62828)

/**
 * 빨간 전체 화면 한 장. 내용([detail]·[content])과 아래 두 버튼.
 *
 * @param startedAt 낙상(알림) 시각. 위에 "방금"·"3분 전"을 보인다 (모르면 null)
 * @param patient 환자 폰이면 true (확인 창 글이 "괜찮으시면"으로 바뀐다)
 * @param name 보호자 화면에서 환자 이름 (확인 창에 쓴다)
 * @param busy 서버 응답을 기다리는 중 (버튼을 끈다)
 * @param footer 버튼 아래 덧붙일 것 (보호자: 알림 목록 보기)
 */
@Composable
fun FallAlarmScreen(
    title: String,
    detail: String,
    startedAt: Long?,
    patient: Boolean,
    name: String,
    busy: Boolean,
    onFinish: (CloseReason) -> Unit,
    content: @Composable ColumnScope.() -> Unit = {},
    footer: @Composable ColumnScope.() -> Unit = {},
) {
    var asking by rememberSaveable { mutableStateOf<CloseReason?>(null) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(10_000) // "○분 전"만 바꾸면 되니 10초마다
            now = System.currentTimeMillis()
        }
    }
    Column(
        Modifier
            .fillMaxSize()
            // 빈 곳을 눌러도 아래 앱 화면(이리 와·조이스틱 등)에 닿지 않게 모든 터치를 여기서 받는다 (2026-12-15 사용자 결정)
            .pointerInput(Unit) { awaitPointerEventScope { while (true) awaitPointerEvent() } }
            .background(AlarmRed)
            .safeDrawingPadding()
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Spacer(Modifier.height(24.dp))
        Text(title, color = Color.White, fontSize = 34.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
        startedAt?.let {
            Text(FallAlarmText.ago(now - it), color = Color.White.copy(alpha = 0.85f), style = MaterialTheme.typography.titleMedium)
        }
        Text(detail, color = Color.White, style = MaterialTheme.typography.titleMedium, textAlign = TextAlign.Center)
        content()
        Spacer(Modifier.height(12.dp))
        Button(
            onClick = { asking = CloseReason.ENDED },
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(64.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = AlarmRed),
        ) { Text(if (busy) "보내는 중…" else "✅ 상황 종료", fontSize = 22.sp, fontWeight = FontWeight.Bold) }
        OutlinedButton(
            onClick = { asking = CloseReason.REPORTED },
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(64.dp),
            colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
        ) { Text("🚑 직접 신고", fontSize = 22.sp, fontWeight = FontWeight.Bold) }
        footer()
    }
    asking?.let { reason ->
        val t = FallAlarmText.confirm(reason, patient, name)
        AlertDialog(
            onDismissRequest = { asking = null },
            title = { Text(t.title) },
            text = { Text(t.text) },
            confirmButton = {
                TextButton(onClick = {
                    asking = null
                    onFinish(reason)
                }) { Text(t.ok) }
            },
            dismissButton = { TextButton(onClick = { asking = null }) { Text("취소") } },
        )
    }
}

/**
 * 환자 폰의 빨간 낙상 화면 (#275). [AppContainer.fallAlarm]이 열려 있는 동안 앱 맨 위를 덮는다.
 * 뒤로 가기로는 닫히지 않는다(실수로 넘기지 않게): [상황 종료]·[직접 신고]로만 끝낸다.
 * 떠 있는 동안은 잠금 화면 위에도 보이고 화면을 켠다 (전체 화면 알림으로 열렸을 때).
 */
@Composable
fun PatientFallAlarm(container: AppContainer) {
    val alarm by container.fallAlarm.state.collectAsStateWithLifecycle()
    val s = alarm ?: return
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    ShowOverLockScreen()
    BackHandler { /* 버튼으로만 끝낸다 */ }
    FallAlarmScreen(
        title = if (s.test) "${s.title} (테스트)" else s.title,
        detail = s.detail,
        startedAt = s.startedAt,
        patient = true,
        name = "",
        busy = busy,
        onFinish = { reason ->
            busy = true
            scope.launch {
                container.fallAlarmActions.finish(reason)
                busy = false
            }
        },
    )
}

/** 이 화면이 보이는 동안만 잠금 화면 위에 띄우고 화면을 켠다. 사라지면 되돌린다 (평소 앱은 잠금 화면 위에 안 보임) */
@Composable
private fun ShowOverLockScreen() {
    val activity = LocalActivity.current ?: return
    DisposableEffect(activity) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            activity.setShowWhenLocked(true)
            activity.setTurnScreenOn(true)
        }
        onDispose {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
                activity.setShowWhenLocked(false)
                activity.setTurnScreenOn(false)
            }
        }
    }
}

/** 낙상 화면 글. 안드로이드에 기대지 않아서 PC에서 테스트한다 */
object FallAlarmText {
    data class Confirm(val title: String, val text: String, val ok: String)

    /** "방금" · "3분 전" · "1시간 5분 전" */
    fun ago(elapsedMs: Long): String {
        val min = (elapsedMs.coerceAtLeast(0) / 60_000).toInt()
        return when {
            min < 1 -> "방금"
            min < 60 -> "${min}분 전"
            min % 60 == 0 -> "${min / 60}시간 전"
            else -> "${min / 60}시간 ${min % 60}분 전"
        }
    }

    /** 버튼을 누르면 한 번 더 묻는 창. 직접 신고는 시뮬레이션이라고 꼭 쓴다 (CLAUDE.md: 실제 119 연락 안 함) */
    fun confirm(reason: CloseReason, patient: Boolean, name: String): Confirm = when (reason) {
        CloseReason.ENDED -> if (patient) {
            Confirm(
                "괜찮으세요?",
                "괜찮으시면 상황을 종료해요. 로봇카는 팔을 접고 집으로 돌아가요. 보호자에게 이미 알렸으면 보호자 화면에도 종료로 남아요.",
                "괜찮아요, 종료",
            )
        } else {
            Confirm(
                "상황을 종료할까요?",
                "${name}님이 괜찮다면 눌러 주세요. 로봇카는 팔을 접고 집으로 돌아가고, ${name}님 폰에도 알려요.",
                "상황 종료",
            )
        }
        CloseReason.REPORTED -> Confirm(
            "119에 신고했다고 남길까요?",
            "데모라서 실제 119에는 연락하지 않아요 (시뮬레이션). 신고 기록을 남기고, 로봇카는 팔을 접고 집으로 돌아가요.",
            "신고 기록 남기기",
        )
    }
}
